use zed_extension_api::{
    self as zed,
    lsp::{Completion, CompletionKind, Symbol, SymbolKind},
    serde_json::{self, Value},
    settings::LspSettings,
    Architecture, CodeLabel, CodeLabelSpan, LanguageServerId, Os, Result, Worktree,
};

const SERVER_NAME: &str = "teal-language-server";

const INSTALL_HELP: &str = "\
teal-language-server was not found. Install it in one of these ways:
  1. luarocks install teal-language-server   (and make sure it is on your PATH)
  2. In a Defold project, run Project > Fetch Libraries / build once so that \
build/plugins/teal/plugins/bin/<platform>/bin/teal-language-server exists
  3. Set its location in Zed settings:
     \"lsp\": { \"teal-language-server\": { \"binary\": { \"path\": \"/path/to/teal-language-server\" } } }
Note: the server needs a tlconfig.lua at the root of the opened worktree.";

struct TealExtension;

impl TealExtension {
    /// Folder name Defold's extension-teal uses for its bundled toolchain.
    fn defold_platform_dir() -> (&'static str, &'static str) {
        let (os, arch) = zed::current_platform();
        match (os, arch) {
            (Os::Mac, Architecture::Aarch64) => ("arm64-macos", "teal-language-server"),
            (Os::Mac, _) => ("x86_64-macos", "teal-language-server"),
            (Os::Linux, Architecture::Aarch64) => ("arm64-linux", "teal-language-server"),
            (Os::Linux, _) => ("x86_64-linux", "teal-language-server"),
            (Os::Windows, _) => ("x86_64-win32", "teal-language-server.bat"),
        }
    }

    fn defold_bundled_binary(worktree: &Worktree) -> Option<String> {
        let (dir, bin) = Self::defold_platform_dir();
        let rel = format!("build/plugins/teal/plugins/bin/{dir}/bin/{bin}");
        // The extension sandbox cannot stat files; the bundled server is a
        // text (shell) script, so a successful text read proves it exists.
        worktree.read_text_file(&rel).ok()?;
        let root = worktree.root_path();
        Some(format!("{}/{}", root.trim_end_matches('/'), rel))
    }
}

impl zed::Extension for TealExtension {
    fn new() -> Self {
        Self
    }

    fn language_server_command(
        &mut self,
        _language_server_id: &LanguageServerId,
        worktree: &Worktree,
    ) -> Result<zed::Command> {
        let settings = LspSettings::for_worktree(SERVER_NAME, worktree).ok();
        let binary = settings.and_then(|s| s.binary);
        let args = binary
            .as_ref()
            .and_then(|b| b.arguments.clone())
            .unwrap_or_default();
        let mut env = worktree.shell_env();
        if let Some(extra) = binary.as_ref().and_then(|b| b.env.as_ref()) {
            env.extend(extra.iter().map(|(k, v)| (k.clone(), v.clone())));
        }

        let command = binary
            .and_then(|b| b.path)
            .or_else(|| worktree.which(SERVER_NAME))
            .or_else(|| Self::defold_bundled_binary(worktree))
            .ok_or_else(|| INSTALL_HELP.to_string())?;

        Ok(zed::Command { command, args, env })
    }

    fn language_server_initialization_options(
        &mut self,
        _language_server_id: &LanguageServerId,
        worktree: &Worktree,
    ) -> Result<Option<Value>> {
        Ok(LspSettings::for_worktree(SERVER_NAME, worktree)
            .ok()
            .and_then(|s| s.initialization_options))
    }

    fn language_server_workspace_configuration(
        &mut self,
        _language_server_id: &LanguageServerId,
        worktree: &Worktree,
    ) -> Result<Option<Value>> {
        Ok(LspSettings::for_worktree(SERVER_NAME, worktree)
            .ok()
            .and_then(|s| s.settings)
            .or_else(|| Some(serde_json::json!({}))))
    }

    fn label_for_completion(
        &self,
        _language_server_id: &LanguageServerId,
        completion: Completion,
    ) -> Option<CodeLabel> {
        let label = completion.label.trim();
        let name = label.split(['(', ' ', ':']).next().unwrap_or(label);
        if name.is_empty() {
            return None;
        }
        let detail = completion
            .detail
            .as_deref()
            .filter(|d| !d.is_empty())
            .map(|d| format!(" {d}"));

        let (code, range) = match completion.kind? {
            CompletionKind::Function | CompletionKind::Method => {
                (format!("{name}()"), 0..name.len())
            }
            CompletionKind::Class
            | CompletionKind::Interface
            | CompletionKind::Struct
            | CompletionKind::Enum => (
                format!("local _: {name}"),
                "local _: ".len().."local _: ".len() + name.len(),
            ),
            CompletionKind::Keyword => {
                return Some(CodeLabel {
                    code: String::new(),
                    spans: vec![CodeLabelSpan::literal(name, Some("keyword".into()))],
                    filter_range: (0..name.len()).into(),
                });
            }
            CompletionKind::Field
            | CompletionKind::Property
            | CompletionKind::Variable
            | CompletionKind::Constant
            | CompletionKind::Module => (name.to_string(), 0..name.len()),
            _ => return None,
        };

        let mut spans = vec![CodeLabelSpan::code_range(range)];
        if let Some(detail) = detail {
            spans.push(CodeLabelSpan::literal(detail, None));
        }
        Some(CodeLabel {
            code,
            spans,
            filter_range: (0..name.len()).into(),
        })
    }

    fn label_for_symbol(
        &self,
        _language_server_id: &LanguageServerId,
        symbol: Symbol,
    ) -> Option<CodeLabel> {
        let name = symbol.name.as_str();
        let (prefix, suffix) = match symbol.kind {
            SymbolKind::Function | SymbolKind::Method => ("function ", "() end"),
            SymbolKind::Class | SymbolKind::Struct => ("record ", " end"),
            SymbolKind::Interface => ("interface ", " end"),
            SymbolKind::Enum => ("enum ", " end"),
            SymbolKind::Variable | SymbolKind::Constant | SymbolKind::Field => ("local ", ""),
            _ => return None,
        };
        let code = format!("{prefix}{name}{suffix}");
        let start = prefix.len();
        Some(CodeLabel {
            spans: vec![CodeLabelSpan::code_range(start - prefix.len()..start + name.len())],
            filter_range: (start..start + name.len()).into(),
            code,
        })
    }
    fn get_dap_binary(
        &mut self,
        adapter_name: String,
        config: zed::DebugTaskDefinition,
        _user_provided_debug_adapter_path: Option<String>,
        worktree: &Worktree,
    ) -> Result<zed::DebugAdapterBinary, String> {
        if adapter_name != "defold-teal" {
            return Err(format!("unknown debug adapter: {adapter_name}"));
        }
        let cfg: zed::serde_json::Value =
            zed::serde_json::from_str(&config.config).map_err(|e| e.to_string())?;
        let port = cfg.get("port").and_then(|v| v.as_u64()).unwrap_or(8172);
        let host = cfg.get("host").and_then(|v| v.as_str()).unwrap_or("127.0.0.1");
        let root = cfg
            .get("projectRoot")
            .and_then(|v| v.as_str())
            .map(str::to_string)
            .unwrap_or_else(|| worktree.root_path());
        let proxy = std::env::current_dir()
            .map_err(|e| e.to_string())?
            .join("defold-dap-proxy.js");
        std::fs::write(&proxy, include_str!("../debug_proxy/defold-dap-proxy.js"))
            .map_err(|e| format!("cannot write debug proxy: {e}"))?;
        Ok(zed::DebugAdapterBinary {
            command: Some(zed::node_binary_path()?),
            arguments: vec![
                proxy.to_string_lossy().into_owned(),
                root,
                port.to_string(),
                host.to_string(),
            ],
            envs: vec![],
            cwd: Some(worktree.root_path()),
            connection: None,
            request_args: zed::StartDebuggingRequestArguments {
                configuration: config.config,
                request: zed::StartDebuggingRequestArgumentsRequest::Attach,
            },
        })
    }

    fn dap_request_kind(
        &mut self,
        _adapter_name: String,
        _config: zed::serde_json::Value,
    ) -> Result<zed::StartDebuggingRequestArgumentsRequest, String> {
        Ok(zed::StartDebuggingRequestArgumentsRequest::Attach)
    }

    fn dap_config_to_scenario(
        &mut self,
        config: zed::DebugConfig,
    ) -> Result<zed::DebugScenario, String> {
        match config.request {
            zed::DebugRequest::Attach(_) => {}
            zed::DebugRequest::Launch(_) => {
                return Err("Defold debugging is attach-only: start the game with Project > Build (debugger.enabled=1)".into())
            }
        }
        Ok(zed::DebugScenario {
            label: config.label,
            adapter: config.adapter,
            build: None,
            config: r#"{"request":"attach","host":"127.0.0.1","port":8172}"#.to_string(),
            tcp_connection: None,
        })
    }
}

zed::register_extension!(TealExtension);
