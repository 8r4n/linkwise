//! One connection to a locally armed IC-7200 supervisor. Never reconnect
//! after timeout or cancellation. Closing the stream is itself a stop signal.
use super::*;
use serde_json::{Value, json};
use tokio::net::UnixStream;

pub struct Attended {
    connection: Mutex<Option<BufReader<UnixStream>>>,
    stopped: tokio::sync::watch::Sender<bool>,
}

fn unavailable(e: impl std::fmt::Display) -> RadioError {
    RadioError::Unavailable(format!("attended supervisor: {e}"))
}

impl Attended {
    pub async fn connect() -> Result<Self, RadioError> {
        if env::var_os("LINKWISE_OLM_CONFIG").is_some()
            || env::var_os("LINKWISE_RADIO_WRITES").is_some()
        {
            return Err(RadioError::PolicyDenied(
                "attended requires exclusive control".into(),
            ));
        }
        let path = env::var_os("LINKWISE_ATTENDED_SOCKET")
            .ok_or_else(|| unavailable("no operator socket"))?;
        let stream = UnixStream::connect(path).await.map_err(unavailable)?;
        Ok(Self::new(stream))
    }

    fn new(stream: UnixStream) -> Self {
        Self {
            connection: Mutex::new(Some(BufReader::new(stream))),
            stopped: tokio::sync::watch::channel(false).0,
        }
    }

    async fn exchange<T: serde::de::DeserializeOwned>(&self, msg: Value) -> Result<T, RadioError> {
        let mut interrupt = self.stopped.subscribe();
        let mut guard = self.connection.lock().await;
        if *interrupt.borrow_and_update() && matches!(msg["op"].as_str(), Some("permit" | "start"))
        {
            return Err(RadioError::PolicyDenied("session stopped".into()));
        }
        let mut stream = guard.take().ok_or_else(|| unavailable("session closed"))?;
        let transaction = timeout(Duration::from_millis(950), async {
            let mut bytes = msg.to_string().into_bytes();
            bytes.push(b'\n');
            stream.write_all(&bytes).await.map_err(unavailable)?;
            let mut buf = Vec::new();
            (&mut stream)
                .take(8192)
                .read_until(b'\n', &mut buf)
                .await
                .map_err(unavailable)?;
            if buf.last() != Some(&b'\n') {
                return Err(unavailable("truncated reply"));
            }
            serde_json::from_slice::<Value>(&buf).map_err(unavailable)
        });
        // A concurrent stop cancels even a stalled transaction. The stream
        // drops before releasing the mutex and EOF trips the supervisor.
        let reply = tokio::select! {
            biased;
            _ = interrupt.changed(), if msg["op"] != "stop" => {
                return Err(unavailable("interrupted, verify release locally"));
            }
            r = transaction => r.map_err(unavailable)??,
        };
        if let Some(reason) = reply["error"].as_str() {
            *guard = Some(stream);
            return Err(RadioError::PolicyDenied(reason.into()));
        }
        let value = serde_json::from_value(reply["data"].clone()).map_err(unavailable)?;
        *guard = Some(stream);
        Ok(value)
    }
}

#[async_trait]
impl RadioControlPort for Attended {
    async fn capabilities(&self) -> Result<RadioCapabilities, RadioError> {
        Ok(RadioCapabilities {
            backend_dump: "attended IC-7200, one local arm, no CAT settings".into(),
            controls: vec![],
            observed_at_utc: chrono::Utc::now().to_rfc3339(),
        })
    }
    async fn state(&self) -> Result<RadioState, RadioError> {
        self.exchange(json!({"op":"state"})).await
    }
    async fn control(&self, id: &str) -> Result<ControlValue, RadioError> {
        if id != "ptt" {
            return Err(RadioError::Unsupported(id.into()));
        }
        self.exchange(json!({"op":"ptt"}))
            .await
            .map(ControlValue::PttState)
    }
    async fn set_control(
        &self,
        _: &str,
        _: ControlValue,
        _: Option<u64>,
    ) -> Result<RadioState, RadioError> {
        Err(RadioError::PolicyDenied(
            "attended settings are local only".into(),
        ))
    }
    fn attended(&self) -> bool {
        true
    }
    async fn telemetry(&self, kind: TelemetryKind) -> Result<Telemetry, RadioError> {
        self.exchange(json!({"op":"telemetry", "kind":kind})).await
    }
    async fn attended_status(&self) -> Result<Option<AttendedStatus>, RadioError> {
        self.exchange(json!({"op":"status"})).await.map(Some)
    }
    async fn attended_heartbeat(
        &self,
        session: &str,
        nonce: &str,
    ) -> Result<AttendedStatus, RadioError> {
        self.exchange(json!({"op":"heartbeat","session":session,"nonce":nonce}))
            .await
    }
    async fn issue_bench_permit(
        &self,
        session: &str,
        revision: u64,
    ) -> Result<BenchPermit, RadioError> {
        self.exchange(json!({"op":"permit","session":session,"revision":revision}))
            .await
    }
    async fn request_ptt(&self, r: PttRequest) -> Result<PttObservation, RadioError> {
        match r.action {
            PttAction::KeyDown => {
                self.stopped.send_replace(true);
                self.exchange(json!({"op":"stop"})).await
            }
            PttAction::KeyUp => {
                self.exchange(
                    json!({"op":"start","session":r.session_id,"permit":r.transmit_permit_id}),
                )
                .await
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn stop_interrupts_pending_request_and_closes_connection() {
        let (a, b) = UnixStream::pair().unwrap();
        let client = Arc::new(Attended::new(a));
        let task = tokio::spawn({
            let c = client.clone();
            async move { c.state().await }
        });
        let mut reader = BufReader::new(b);
        let mut line = String::new();
        reader.read_line(&mut line).await.unwrap();
        assert_eq!(line.trim(), r#"{"op":"state"}"#);
        let down = client
            .request_ptt(PttRequest {
                action: PttAction::KeyDown,
                session_id: None,
                transmit_permit_id: None,
            })
            .await;
        assert!(down.is_err());
        assert!(task.await.unwrap().is_err());
        assert_eq!(reader.read_line(&mut line).await.unwrap(), 0);
        assert!(matches!(
            client.issue_bench_permit("old", 1).await,
            Err(RadioError::PolicyDenied(_))
        ));
    }
}
