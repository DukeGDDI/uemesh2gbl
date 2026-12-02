# Side quests PDF source

### ▶ [Watch the demo video](https://youtu.be/rUunvoHXqoQ)

<a href="https://youtu.be/rUunvoHXqoQ"><img src="img/video_thumbnail.jpg" alt="Demo video: Technical Art Final, UE Mesh 2 GBL, presented by Rodney Aiglstorfer" width="360"></a>

`sidequests.html` is the source of [`../Sidequests.pdf`](../Sidequests.pdf). Its screenshots are copies of
ones in `../breakdown/img/`.

Rebuild the PDF (macOS, Google Chrome) from the repository root:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --no-pdf-header-footer \
  --print-to-pdf=docs/Sidequests.pdf "file://$PWD/docs/sidequests/sidequests.html"
```
