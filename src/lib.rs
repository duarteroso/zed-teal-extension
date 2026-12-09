use zed_extension_api::{
    self as zed,
    lsp::{Completion, CompletionKind, Symbol, SymbolKind},
    serde_json::{self, Value},
    settings::LspSettings,
    CodeLabel, CodeLabelSpan, LanguageServerId, Result, Worktree,
};

const SERVER_NAME: &str = "teal-language-server";

const INSTALL_HELP: &str = "\
teal-language-server was not found. Install it with:
  luarocks install teal-language-server   (and make sure it is on your PATH)
Or set its location in Zed settings:
  \"lsp\": { \"teal-language-server\": { \"binary\": { \"path\": \"/path/to/teal-language-server\" } } }
Note: the server needs a tlconfig.lua at the root of the opened worktree.";

struct TealExtension;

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
}

zed::register_extension!(TealExtension);
