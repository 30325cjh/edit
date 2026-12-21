# Gemini Video Studio

Windows desktop AI-assisted video editor prototype.

## Automatic updates

The packaged Windows app checks the GitHub Releases endpoint when it starts. If a newer build exists, it asks before downloading and applying it. You can also use the **업데이트 확인** button.

Every successful build on the `main` branch publishes or replaces the `latest` prerelease asset:
`GeminiVideoStudio-Windows.zip`.

The updater replaces only the application executable and bundled runtime folder. Project files saved elsewhere and the Gemini API key stored in Windows application settings are kept.

## Build

GitHub Actions builds the Windows app from `app.py`, `updater.py`, and `requirements.txt`. The Actions artifact is retained for 30 days; the release asset is used by the in-app updater.

Gemini API key is entered in app settings or read from `JEMINI_API` / `GEMINI_API_KEY` environment variables. Never commit API keys.
