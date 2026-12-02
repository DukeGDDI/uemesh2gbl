# Side quests PDF source

`sidequests.html` is the source of [`../Sidequests.pdf`](../Sidequests.pdf). Its screenshots are copies of
ones in `../breakdown/img/`.

Rebuild the PDF (macOS, Google Chrome) from the repository root:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --no-pdf-header-footer \
  --print-to-pdf=docs/Sidequests.pdf "file://$PWD/docs/sidequests/sidequests.html"
```
