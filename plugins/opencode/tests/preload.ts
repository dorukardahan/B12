// "bun test" alone, without the script in package.json, must not ask the daemon of the person who runs it: it searches their store.
process.env.B12_DISABLE_DAEMON = "1"
