# Human Commentary

This directory contains markdown commentary files for each sandbox technology.
These are displayed in the "Human Commentary" section of each sandbox column
in the web UI.

## How to contribute

1. Edit (or create) the markdown file for the sandbox you want to comment on:

   ```
   app/sandbox_app/commentary/firejail.md
   app/sandbox_app/commentary/bwrap_netns.md
   app/sandbox_app/commentary/bwrap_slirp.md
   app/sandbox_app/commentary/nsjail.md
   ```

2. Use standard Markdown syntax. The renderer supports:
   - `# Headings` (h1 through h4)
   - `**bold**` and `*italic*`
   - `- bullet lists`
   - `` `inline code` ``
   - Fenced code blocks (``` ``` ```)
   - `> blockquotes`
   - Paragraphs (separated by blank lines)

3. The files are loaded by the Flask API at startup and served to the frontend.
   After editing, restart gunicorn to pick up changes:

   ```bash
   # Inside the VM:
   sudo systemctl restart sandbox-gunicorn

   # Or from the host:
   vagrant ssh -c "sudo systemctl restart sandbox-gunicorn"
   ```

4. The filename must match the sandbox key exactly:
   - `firejail.md` for the Firejail sandbox
   - `bwrap_netns.md` for Bubblewrap + NetNS
   - `bwrap_slirp.md` for Bubblewrap + slirp4netns
   - `nsjail.md` for nsjail

5. Since these files live in the `app/` directory which is synced into the VM
   via Vagrant, your edits on the host are immediately available inside the VM.
   Just restart gunicorn after editing.

## Suggested structure

Each commentary file is free-form, but a useful structure is:

```markdown
# <Sandbox Name> Commentary

## First Impressions
What stood out when first using this tool.

## Permissions Model
How privilege escalation is handled, what runs as root and why.

## What Surprised Me
Gotchas, unexpected behaviours, things that took debugging.

## When I'd Choose This
Situations where this tool is the right fit.
```
