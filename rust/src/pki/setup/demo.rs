//! Two throwaway raw public keys. No input, files, credentials, sockets or modem.
use crate::{
    chat_cli::pki_chat::demo::{Station, exchange},
    pki::{ChatTls, other},
};
use std::io::{self, Write};

fn handshake(a: &mut ChatTls, b: &mut ChatTls) -> io::Result<()> {
    for _ in 0..8 {
        for caller in [true, false] {
            let (sender, receiver) = if caller {
                (&mut *a, &mut *b)
            } else {
                (&mut *b, &mut *a)
            };
            while let Some(bytes) = sender.next()? {
                if !receiver.receive(&bytes)?.is_empty() {
                    return Err(other("unexpected application data during demo handshake"));
                }
            }
        }
        if !a.strict_incomplete()
            && !b.strict_incomplete()
            && !a.wants_write()
            && !b.wants_write()
            && a.session_id()? == b.session_id()?
        {
            return Ok(());
        }
    }
    Err(other("could not complete both demo TLS bindings"))
}

pub(super) fn run() -> io::Result<()> {
    aws_lc_rs::try_fips_mode().map_err(other)?;
    let caller = Station::new("AA1AA", true)?;
    let responder = Station::new("BB2BB", false)?;
    let context = caller.binding(&responder)?;
    let mut a = ChatTls::demo_channel(&caller.key, &responder.key, responder.call, true, &context)?;
    let mut b = ChatTls::demo_channel(&responder.key, &caller.key, caller.call, false, &context)?;
    handshake(&mut a, &mut b)?;
    exchange(&caller, &mut a, &responder, &mut b)?;
    let mut output = io::stdout().lock();
    writeln!(
        output,
        "Local demo only. Temporary keys pinned in memory. No issuer, enrollment, modem or radio."
    )?;
    writeln!(
        output,
        "Verified, encrypted. TLS 1.3 with {}.",
        a.key_exchange()
    )?;
    writeln!(
        output,
        "{} -> {} and {} -> {}. Signed text and receipts verified both ways.",
        caller.call, responder.call, responder.call, caller.call
    )?;
    writeln!(
        output,
        "Station credentials and encryption defaults are unchanged."
    )
}

#[cfg(test)]
mod tests {
    #[test]
    fn isolated_two_way_exchange() {
        super::run().unwrap();
    }
}
