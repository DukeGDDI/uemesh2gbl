# Breakdown PDF source

`breakdown.html` is the source of [`../Breakdown.pdf`](../Breakdown.pdf). The screenshots in `img/` were taken from the
real app; the charts are inline SVG in the HTML.

Rebuild the PDF (macOS, Google Chrome) from the repository root:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --no-pdf-header-footer \
  --print-to-pdf=docs/Breakdown.pdf "file://$PWD/docs/breakdown/breakdown.html"
```
