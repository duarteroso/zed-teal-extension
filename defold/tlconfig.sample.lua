-- Sample tlconfig.lua for a Defold project that uses extension-teal (v1.6) and
-- the generated Defold API types.
--
-- Copy this file to <project root>/tlconfig.lua and copy defold.d.tl next to it
-- (project root, or any folder listed in include_dir below).
--
-- The first three keys are exactly what extension-teal documents. The only
-- addition is `global_env_def`, which tells tl/cyan to load `defold.d.tl` as the
-- global environment (go, gui, vmath, msg, sys, hash, vector3, ...). Without it
-- every use of those globals is a type error.
return {
	gen_target = "5.1",
	gen_compat = "off",
	include = { "**/*.tl" },

	-- Loads defold.d.tl (module name "defold") before type checking.
	global_env_def = "defold",

	-- Optional: keep the declaration file out of the source root, e.g. in types/defold.d.tl.
	-- Required when the file is not at the project root: without it cyan fails with
	-- "could not predefine module 'defold'".
	-- include_dir = { "types" },
}
