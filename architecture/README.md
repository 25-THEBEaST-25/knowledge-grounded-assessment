# System architecture diagram

The final diagram of the whole system, for the project report. [docs/architecture.md](../docs/architecture.md#the-whole-system)
explains it.

| File | Use |
| --- | --- |
| `system-architecture.mmd` | The source (Mermaid). Edit only this one |
| `system-architecture.png` | For Word or PDF reports: place it upright on A4, at the full text width (about 17 cm) |
| `system-architecture.svg` | The same without loss at any size |

**Reading it.** Yellow with a thick border: a page where a person must decide (numbered). Grey: other browser pages. White:
FastAPI routers and services. Purple: AI (Gemini, and PaddleOCR on the server). Blue: stores. In brackets: `visual_evaluator` takes the
place of `text_evaluator` for drawings, if it is switched on.

## Export again

The renderer is not part of this repository and must not be added to it: `npx` keeps it in its own cache. From this folder,
with Node.js 22 (the first run also downloads a browser, about 600 MB on disk):

```bash
npx -y @mermaid-js/mermaid-cli@12.2.0 -i system-architecture.mmd -o system-architecture.svg -b white
npx -y @mermaid-js/mermaid-cli@12.2.0 -i system-architecture.mmd -o system-architecture.png -b white --size 3400
```

Use this version: another one may place the boxes differently. Then look at the PNG: no text cut off or crossed by an arrow. The title of the
"FastAPI services" frame is moved to a free place by `translateX` in the source, which may need another value after a change.
The font is Arial; without it the text can have another width.
