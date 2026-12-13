//! Reusable radio-free station replay and paired policy benchmark.
//!
//! Build/run with --features station-evaluation. Uses a paused current-thread
//! Tokio clock and ScriptedShadow only. No radio, native audio, network provider,
//! stock modem, real message payload or evaluator-admin MCP tools are opened.
use linkwise::olm::evaluation::{DEFAULT_MANIFEST, Split, run};
use std::{env, fs, path::PathBuf};

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let mut args = env::args().skip(1);
    let mut output = None;
    let mut manifest = None;
    let mut split = Split::Development;
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--output" => {
                output = Some(PathBuf::from(
                    args.next().ok_or("--output needs a new directory")?,
                ))
            }
            "--manifest" => {
                manifest = Some(PathBuf::from(
                    args.next().ok_or("--manifest needs a JSON path")?,
                ))
            }
            "--split" => {
                split = match args.next().as_deref() {
                    Some("development") => Split::Development,
                    Some("heldout") => Split::Heldout,
                    _ => return Err("--split must be development or heldout".into()),
                }
            }
            "--help" | "-h" => {
                println!(
                    "station-policy-bench [--manifest FILE] [--split development|heldout] --output NEW_DIRECTORY\n\nRequires a build with --features station-evaluation. Default split is development.\nThe versioned manifest fixes both policies, six synthetic families, seed splits,\nbudgets, deadlines and the paired bootstrap procedure. Existing output is refused.\nWrites manifest, source hashes, privileged latent worlds, policy observations and\noutcomes, summary and immutable station journals. This is synthetic local-client\ntransfer evidence. CMS/recipient delivery and physical radio behavior are unknown."
                );
                return Ok(());
            }
            _ => return Err(format!("unknown argument: {arg}").into()),
        }
    }
    let text = match manifest {
        Some(path) => fs::read_to_string(path)?,
        None => DEFAULT_MANIFEST.into(),
    };
    let manifest: serde_json::Value = serde_json::from_str(&text)?;
    let output = output.ok_or("--output is required")?;
    tokio::time::pause();
    let summary = run(&manifest, split, &output).await?;
    println!("{}", serde_json::to_string(&summary)?);
    Ok(())
}
