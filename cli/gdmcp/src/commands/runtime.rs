use serde_json::{json, Value};

use crate::{
    args::parse_value,
    cli::{RuntimeCommand, RuntimeNodesCommand},
    client::ApiClient,
    error::CliError,
};

use super::tool_call::{call, call_with_options};

pub fn run(client: &ApiClient, command: RuntimeCommand) -> Result<Value, CliError> {
    match command {
        RuntimeCommand::Info => call(
            client,
            "get_runtime_info",
            json!({}),
            false,
            true,
            None,
            None,
            None,
        ),
        RuntimeCommand::Tree { depth, fields } => call(
            client,
            "get_runtime_scene_tree",
            json!({"max_depth": depth.unwrap_or(6)}),
            false,
            true,
            fields,
            None,
            None,
        ),
        RuntimeCommand::Nodes(nodes) => match nodes {
            RuntimeNodesCommand::Get { node_path } => call(
                client,
                "inspect_runtime_node",
                json!({"node_path": node_path}),
                false,
                true,
                None,
                None,
                None,
            ),
            RuntimeNodesCommand::Set {
                node_path,
                property,
                value,
                value_json,
            } => call(
                client,
                "update_runtime_node_property",
                json!({
                    "node_path": node_path,
                    "property_name": property,
                    "property_value": parse_value(value, value_json)?
                }),
                false,
                true,
                None,
                None,
                None,
            ),
            RuntimeNodesCommand::Call {
                node_path,
                method,
                arguments,
            } => {
                let parsed_args: Value = arguments
                    .as_deref()
                    .map(|s| {
                        serde_json::from_str(s).map_err(|e| {
                            CliError::InvalidArguments(format!("invalid JSON arguments: {e}"))
                        })
                    })
                    .transpose()?
                    .unwrap_or(Value::Array(vec![]));
                call(
                    client,
                    "call_runtime_node_method",
                    json!({
                        "node_path": node_path,
                        "method_name": method,
                        "arguments": parsed_args
                    }),
                    false,
                    true,
                    None,
                    None,
                    None,
                )
            }
        },
        RuntimeCommand::Trace {
            node_path,
            properties,
            frames,
            session_id,
            timeout_ms,
            max_bytes,
        } => {
            let invalid = properties.is_empty()
                || properties.len() > 8
                || properties.iter().enumerate().any(|(index, field)| {
                    field.is_empty()
                        || field.trim() != field
                        || field.contains([':', '/', '.'])
                        || properties[..index].contains(field)
                });
            if invalid {
                return Err(CliError::InvalidArguments(
                    "trace requires 1 to 8 unique direct property names".into(),
                ));
            }
            let arguments = json!({"properties": properties, "frames": frames});
            run_diagnostic(
                client,
                "trace_runtime_properties",
                node_path,
                arguments,
                session_id,
                timeout_ms,
                max_bytes,
            )
        }
        RuntimeCommand::DiagnoseAnimation {
            node_path,
            skeleton_path,
            session_id,
            timeout_ms,
        } => {
            let mut arguments = json!({});
            if let Some(skeleton_path) = skeleton_path {
                arguments["skeleton_path"] = Value::String(skeleton_path);
            }
            run_diagnostic(
                client,
                "diagnose_runtime_animation",
                node_path,
                arguments,
                session_id,
                timeout_ms,
                None,
            )
        }
        RuntimeCommand::Screenshot {
            save_path,
            format,
            viewport_path,
        } => {
            let mut arguments = json!({"save_path": save_path, "format": format});
            if let Some(viewport_path) = viewport_path {
                arguments["viewport_path"] = Value::String(viewport_path);
            }
            call(
                client,
                "get_runtime_screenshot",
                arguments,
                false,
                true,
                None,
                None,
                None,
            )
        }
    }
}

fn run_diagnostic(
    client: &ApiClient,
    tool: &str,
    node_path: String,
    mut arguments: Value,
    session_id: Option<u32>,
    timeout_ms: Option<u32>,
    max_bytes: Option<u32>,
) -> Result<Value, CliError> {
    if !node_path.starts_with("/root/") || node_path.len() == "/root/".len() {
        return Err(CliError::InvalidArguments(
            "provide an absolute runtime node path under /root/".into(),
        ));
    }
    arguments["node_path"] = Value::String(node_path);
    if let Some(id) = session_id {
        arguments["session_id"] = json!(id);
    }
    if let Some(ms) = timeout_ms {
        arguments["timeout_ms"] = json!(ms);
    }
    let reply = call_with_options(
        client,
        tool,
        arguments,
        false,
        true,
        None,
        None,
        None,
        None,
        max_bytes.map(|n| n as usize),
    )?;
    if let Some(status @ ("error" | "timeout" | "stale" | "pending" | "no_active_sessions")) =
        reply.pointer("/data/status").and_then(Value::as_str)
    {
        let reason = reply
            .pointer("/data/message")
            .or_else(|| reply.pointer("/data/error_code"))
            .and_then(Value::as_str)
            .unwrap_or(status);
        return Err(CliError::Api(format!("{tool}: {reason}")));
    }
    Ok(reply)
}
