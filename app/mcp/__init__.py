"""FlowPilot MCP server (plan: docs/MCP_PLAN.md).

An MCP server mounted inside the FastAPI process at /mcp/ through which an
AI agent (Claude Code) generates, tracks, views, downloads and recovers Google
Flow work. The modules:

    errors.py      one error object for everything (meaning, next action, playbook)
    ledger.py      durable memory under dataDir/mcp (tags, attempts, outcomes, refusals)
    media.py       ffmpeg/ffprobe: contact sheets, frames, thumbnails, audio summary
    backend.py     the engine/service calls, locks taken at this boundary
    refs.py        reference resolution (tags, prefixes, files, tag@4k)
    recall.py      project digest from registry/manifest/last_scan + ledger
    dispatcher.py  the single background worker: queue -> submit -> track -> retry
    server.py      MCPServer, tools, resources, prompts
"""
