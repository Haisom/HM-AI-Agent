# Reverse Engineer Anything in hAIsom

hAIsom includes the original DOL parser and virtual address mapper from
[morluto/rea](https://github.com/morluto/rea/tree/1c71f9a997f234b670b9695cd959e1673be22f5c/src).
The [MIT license](../third_party/rea/LICENSE) travels with the modules.
This feature works on its own in any selected local workspace with a
supported DOL. The PS2 project, Codex, model weights, external providers
and the full REA application are optional.

## Quick check

Run from the hAIsom checkout with Node.js 24 on PATH. The check uses a
synthetic header and confirms that REA rejects an invalid entry point.

```powershell
python -S -B main.py --rea status --json
```

To inspect your own Wii or GameCube program, set `--root` to its project
and supply a relative path. Replace the examples with existing file names.

```powershell
python -S -B main.py --root C:\MOSIAH\MyProject --rea inspect "new build.dol"
python -S -B main.py --root C:\MOSIAH\MyProject --rea map "new build.dol" 0x80004000
python -S -B main.py --root C:\MOSIAH\MyProject --rea compare old.dol "new build.dol" --json
```

Use the same commands starting with `/rea` in hAIsom chat or `--tools` mode.
The next chat question can refer to the result. The analysis itself uses
no model. A missing runtime produces a local error and no download.

## AI clients

Generate the settings for either client layout. Replace `MyProject` with
the workspace to expose. Keep the generated machine-specific paths local.

```powershell
python -I -S -B haisom_connector.py --config mcpServers --root C:\MOSIAH\MyProject
python -I -S -B haisom_connector.py --config servers --root C:\MOSIAH\MyProject
```

Merge the generated entry into a trusted local client's MCP configuration.
Reload the server. The tool name is `haisom_rea`. The server also offers
[`haisom_collaborate`](collaboration.md). Selecting PS2-to-Wii-Recomp enables `haisom_delegate`.
With no `--root`, REA uses the hAIsom checkout and delegation uses its sibling
PS2-to-Wii-Recomp workspace. The client can see the metadata it requests.

| Request | Arguments |
|---|---|
| Self-test | `{"action":"status"}` |
| Header | `{"action":"inspect","path":"new.dol"}` |
| Address | `{"action":"map","path":"new.dol","address":"0x80004000"}` |
| Layout delta | `{"action":"compare","path":"old.dol","other":"new.dol"}` |

## Interpretation

- hAIsom reads the first 256 bytes and file length. The Node.js process receives
  that metadata, the optional address and the bundled REA modules. It has
  no model, shell, game execution, network or file write requirement.
- Inspect reports the entry point, its file offset, text and data sizes,
  declared BSS and actual zero-fill bytes. Numeric sizes are bytes.
- Map translates one address. Uninitialized BSS and unmapped memory do
  not have file offsets. Only header-backed resident mappings are available.
- Compare subtracts old measurements from new ones. Identical layout
  says nothing about the code or behavior in those sections.
- This integration covers REA's GameCube/Wii DOL modules. It does not
  perform disassembly, run Ghidra, analyze PS2 ELF or map dynamic overlays.

Run `python -S -B -m unittest discover -s tests -p test_rea.py` for the
synthetic fixtures. The four real parser tests require Node.js.
