# Cookies for yt-dlp downloads

This folder is gitignored except this README. Never commit cookie files.

`online_reader._download_social` reads a Netscape-format `cookies.txt` for
social URL downloads (YouTube, Facebook, Instagram, Reddit, X, TikTok,
Pinterest) and passes its path to yt-dlp as `--cookies`. Cookie values are
never logged or copied into results.

Resolution order for a URL (`online_reader.cookies_file_for`):

1. `SVAF_COOKIES_<PLATFORM>` (for example `SVAF_COOKIES_YOUTUBE`)
2. `SVAF_COOKIES_FILE` (generic)
3. `cookies/<platform>.txt` in this folder (for example `cookies/youtube.txt`)
4. `cookies/cookies.txt`

Platform names: `youtube`, `facebook`, `instagram`, `reddit`, `twitter`,
`tiktok`, `pinterest`. A missing or empty env/explicit path raises
`RuntimeError`; auto-discovered files are used only when present.

To export cookies from a browser you are signed in to, use a Netscape
`cookies.txt` exporter (for example the "Get cookies.txt LOCALLY" extension) on
`youtube.com`, save it as `cookies/youtube.txt`, then rerun the pipeline:

```powershell
svaf pipeline "https://www.youtube.com/watch?v=..." -o output/pipeline/my-run --timeout 3600
```

Use a dedicated account and rotate/delete the file when done.
