(if_statement "end" @end) @indent
(do_statement "end" @end) @indent
(repeat_statement "until" @end) @indent

(while_statement (while_body "end" @end)) @indent
(generic_for_statement (for_body "end" @end)) @indent
(numeric_for_statement (for_body "end" @end)) @indent

(function_statement body: (function_body "end" @end)) @indent
(anon_function body: (function_body "end" @end)) @indent
(record_declaration record_body: (record_body "end" @end)) @indent
(interface_declaration interface_body: (interface_body "end" @end)) @indent
(enum_declaration enum_body: (enum_body "end" @end)) @indent
(anon_record record_body: (record_body "end" @end)) @indent
(anon_interface interface_body: (interface_body "end" @end)) @indent

(_ "[" "]" @end) @indent
(_ "{" "}" @end) @indent
(_ "(" ")" @end) @indent
