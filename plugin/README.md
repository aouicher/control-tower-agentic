# Control Tower plugin

Installs the [Control Tower kit](https://github.com/aouicher/control-tower-agentic): an Obsidian vault, Claude skills and optional scheduled reports for knowledge work.

```
/plugin marketplace add aouicher/control-tower-agentic
/plugin install control-tower@control-tower
/control-tower:install
```

`/control-tower:install` asks before downloading the kit into `~/control-tower-kit`, then runs the kit's guided install: the language, four questions, a summary and one yes. It takes the same arguments as the kit's `/install-control-tower` (`routines`, or an answers file).

The plugin holds only this skill. Everything else lives in the kit, which stays a git checkout so that it can be updated ([Updating](https://github.com/aouicher/control-tower-agentic/blob/main/docs/updating.md)).
