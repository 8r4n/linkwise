//! Linkwise radio-control service and portable modem research components.
//!
//! The current executable provides an MCP stdio adapter over the
//! [`radio::RadioControlPort`] contract. It supports simulation, a one-shot
//! simulated PTT bench and Hamlib/`rigctld`. On Linux the optional
//! `attended-ptt` feature adds a connection to a locally armed IC-7200
//! supervisor. Only that route can request physical key-up through MCP.
//! Native modem codecs, audio capture and host stream transports
//! are complemented by a deterministic session runtime and foreground device
//! simulation; they do not yet form a qualified live modem.
//! See `docs/modem.md` for implemented behavior and remaining integration.
//!
//! Contributor architecture and invariants are documented in
//! `docs/developer-guide.md`; MCP client workflows are in
//! `docs/mcp-usage.md`.

pub mod api;
pub mod audio;
#[cfg(feature = "demo")]
pub mod demo;
pub mod host;
pub mod mcp;
pub mod modem;
pub mod olm;
pub mod platform;
pub mod radio;
pub mod signals;

pub mod winlink;
