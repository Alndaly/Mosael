<p align="center">
  <img src="brand/mosael-wordmark.png" alt="Mosael" width="440" />
</p>

<h1 align="center">Mosael — local-first AI video studio for Mac &amp; Windows</h1>

<p align="center">
  <strong>Generate, edit and dub AI video on your own computer.</strong><br />
  Bring your own API keys for Seedance, Kling, Gemini Omni, Wan and more — or your own ComfyUI — then cut on a timeline,
  clone a voice, translate and lip-sync, make a photo talk, and turn a product photo into a narrated short.
</p>

<p align="center">
  <a href="https://github.com/Alndaly/Mosael/releases/latest"><strong>Download for macOS / Windows</strong></a> ·
  <a href="https://mosael.com/en">Website</a> ·
  <a href="https://mosael.com/en/docs/start/intro">Guide</a> ·
  <a href="https://mosael.com/en/workflows">Workflow templates</a> ·
  <a href="https://mosael.com/en/docs/about/contact#wechat">WeChat community</a> ·
  <a href="https://x.com/KindaHuaX">Maker on X</a>
</p>

**English** | [简体中文](README.zh-CN.md)

Mosael is a desktop app that takes a video from idea to upload: **AI generation, a multi-track editor, voice cloning
and dubbing, digital humans, workflow automation and publishing in one place**. Connect your own providers or use Mosael Cloud credits.
Your projects and media stay on your computer by default.

![Mosael: the story board, the editing timeline and a 3D scene with its camera path, layered as overlapping windows](docs/media/readme-showcase.en.png)

<p align="center"><sub>Unaltered captures, composed like the homepage · <a href="website/public/media/homepage/en">Original screenshots</a> · <a href="docs/media/mosael-promo.mp4">Watch the tour</a> · <a href="docs/media/README.md">Media credits</a></sub></p>

## Download

| Platform | Installer | Notes |
| --- | --- | --- |
| macOS | `Mosael-<version>-arm64.dmg` | Apple silicon (M-series); signed and notarized |
| Windows | `Mosael-Setup-<version>.exe` | Windows 10 / 11, x64 |

Get the latest stable build from the **[download page](https://dl.mosael.com/mosael/latest/index.html)** or
**[GitHub Releases](https://github.com/Alndaly/Mosael/releases/latest)**. Free for personal,
non-commercial use — see [License](#license).

Launch the installed app directly. It starts the bundled backend (default `127.0.0.1:8800`), loads the frontend and
starts the publishing executor; nothing needs to be launched by hand. If a healthy Mosael backend is already listening
on port 8800, the desktop app reuses it. Local features work without setup; before using AI chat, image or video
generation, voice-over or transcription, add a connection under **Settings → AI Chat / AI Image / AI Video / AI Audio**,
or connect your ComfyUI under **Plugins**.

## What you can make

Official [workflow templates](https://mosael.com/en/workflows) are complete pipelines: import one, point it at your own
models and footage, and run it. A few of them:

| Template | What it does |
| --- | --- |
| [Product photo → narrated promo short](https://mosael.com/en/workflows/product-pitch-short) | Beat-by-beat script from hook to call to action, a product shot per beat, voice-over and on-screen captions, exported vertical — using only the selling points you give it |
| [Product → presenter-led short](https://mosael.com/en/workflows/product-pitch-presenter) | A character from your asset library speaks the hook and the call to action; the beats in between show the product |
| [Flat-lay photo → on-model shots and clips](https://mosael.com/en/workflows/product-on-model) | Up to 12 scenes, a vertical on-model image for each, animated when a video model is available |
| [Topic → finished video](https://mosael.com/en/workflows/full-video-generation) | Script, characters, storyboard and a 3D blockout per shot, then first frames, video, narration and subtitles assembled in order |
| [Video translation with lip-sync](https://mosael.com/en/workflows/translated-dub-lipsync) | Transcribe, translate and subtitle every line, dub it in a cloned voice, then re-sync the speaker's lips |
| [Long video → vertical clips](https://mosael.com/en/workflows/highlight-shorts) | Up to 12 stand-alone passages from a talk, interview or stream, each on its own vertical timeline with captions |
| [Script → talking-head video](https://mosael.com/en/workflows/talking-script-video) | One portrait and a script become a talking video with subtitles timed to the voice |
| [Why a video went viral](https://mosael.com/en/workflows/viral-video-breakdown) | Data, top comments and the transcript of a Douyin, Xiaohongshu or Bilibili video become a breakdown and a script outline |

Others cover transcript-based cleanup of talking-head footage, translated dubbing with subtitles only, montages from
your own footage, fabric lookbooks, and account and comment analysis.

![The workflow template gallery: topic to video, transcript cleanup, translated dubbing, lip-sync, long video to vertical clips, product on-model shots and more](website/public/media/screens/en/workflow-templates.png)

## Features

### AI video, image and music generation with your own API keys

Choose a supported model in AI Studio to generate images, video, music or sound effects. The model determines which
controls and inputs you can use, from a text prompt to a reference image or first and last frames. Results go to the
media library with their generation settings. Mosael records usage and charges as reported by the provider.

[AI Studio](https://mosael.com/en/docs/guides/ai-studio) · [Model connections](https://mosael.com/en/docs/guides/providers)

### ComfyUI client: workflows become models and tools

Connect a ComfyUI server on this computer or your LAN — or let Mosael start one you already installed, or install one
for you (Apple silicon, Windows or Linux with NVIDIA). Every saved workflow becomes a model you can pick in AI Studio
and on boards, and a tool the agent and workflows can run. The **model library** lists the server's checkpoints, LoRAs
and other files with preview images, base model and trigger words, and downloads what's missing; the **workflow
library** organizes workflows in folders, creates and imports them, and completes missing models and custom nodes. An
**simplified form** shows only the few fields others need to fill in, and the desktop **ComfyUI workbench** opens ComfyUI's own
canvas with Mosael's model library, missing items, form and run results docked beside it. Mosael doesn't replace
ComfyUI's own interface — it puts your workflows next to cloud models, the editor and automation. [Generating with ComfyUI](https://mosael.com/en/docs/guides/comfyui)

![ComfyUI model library with previews, base model and file size](website/public/media/screens/en/model-library.png)

### AI video editor: timeline, transcript editing and subtitles

Edit on multiple timelines and tracks with overwrite and insert modes, linked picture and sound, ripple edits and the
usual J / K / L, I / O and Q / W shortcuts. Cut by deleting words in the transcript, import and export .srt / .vtt
captions, stack bilingual subtitles, grade with curves, presets and LUTs, and normalize loudness on export. People and
agents can edit the same timeline at once, and ⌘Z undoes only your own step. [Editing & color](https://mosael.com/en/docs/guides/editing)

### Voice cloning, AI dubbing and video translation

Dub a subtitle track line by line. To clone a voice **locally**, use **Qwen3-TTS Base (0.6B or 1.7B)** with a reference clip and its transcript,
or **F5-TTS**, which can transcribe the clip for you. **Qwen3-TTS CustomVoice** offers built-in voices without a reference clip.
For hosted voiceover, choose an enabled connection and model, then a speaker. ElevenLabs, MiniMax and SiliconFlow offer
preset voices. You can also use **CosyVoice** clones in your Alibaba Bailian account, free Edge voices, OpenAI or Volcengine.
Every engine has speed control (engines without their own speed parameter are time-stretched after synthesis, keeping pitch).
Split a clip into voice and background, denoise it, or keep only the voice. The translated-dubbing templates transcribe,
translate, subtitle and dub a whole video, and can re-sync the speaker's lips. [Voice-over](https://mosael.com/en/docs/guides/editing#voiceover)

![Dubbing a subtitle track with a locally cloned voice in the editor](website/public/media/screens/en/subtitle-dub.png)

### AI digital humans: talking photos and lip-sync

Turn a portrait or a character asset plus a voice-over into a talking video with OmniHuman (Jimeng), Kling Avatar,
HeyGen Avatar IV, Hedra Character-3 or Wan, or re-sync the lips of existing footage with Bailian videoretalk, Kling or
HeyGen. A real person needs a consent declaration before their face or voice is used.
[Digital humans](https://mosael.com/en/docs/guides/digital-humans)

### Workflow automation

Connect models, media and tools on a visual node canvas. Required inputs are checked before anything runs, and
references that could never resolve are caught up front. Run a flow by hand, on a schedule or from a webhook, or let the
agent call it. [Workflows](https://mosael.com/en/docs/guides/workflows) · [Scheduled tasks](https://mosael.com/en/docs/guides/scheduler)

### AI infinite canvas

Lay documents, media, character assets, 3D scenes and generations side by side on an infinite board. Connections pass
text and reference media to generation; cells transcribe, translate, denoise or split a grid on their own; a timeline
cell gives you a rough cut on the board. Comments, mentions and markers keep review anchored.
[Creative boards](https://mosael.com/en/docs/guides/boards)

![Documents, references and generation cells on an infinite canvas](website/public/media/screens/en/boards.png)

### 3D previs and Blender

Arrange objects and lighting, keyframe cameras and objects on one timeline, and watch the shot and the camera path side
by side. Use the frame, first/last frames or the camera preview video as a reference for the image or video model you
choose. Import GLB/glTF and exchange scenes with Blender through its MCP connection; advanced modeling and simulation
stay in Blender. [3D scenes & animation](https://mosael.com/en/docs/guides/scenes)

### Agent, media library, notes and documents

The agent reads project context and uses tools across media, notes, boards, scenes, editing and workflows; actions that
need approval show a confirmation card. Import footage, record your screen or camera, or download a supported video
URL; PDFs, Word files, slides and spreadsheets are parsed into text on your machine. Notes keep scripts and research,
and a selected passage can be polished, rewritten or translated with each change shown for approval. Recurring
characters, locations and props live in the asset library, along with poses and outfits that fit any character — `@`
one while generating and its references come along; a pose is sent as a dedicated pose reference for the shot's camera
angle. The Assets page's reference library brings in external atlases, with the PoseAtlas pose and outfit atlas built in.
[AI Studio & agents](https://mosael.com/en/docs/guides/ai-studio) · [Media library](https://mosael.com/en/docs/guides/media) · [Notes](https://mosael.com/en/docs/guides/notes) · [Asset library](https://mosael.com/en/docs/guides/assets)

### Publish to Douyin, TikTok, Bilibili, Xiaohongshu and YouTube

Browser Pool keeps persistent sign-ins and proxies for several accounts. Each platform takes the content it supports —
video on every one of them, **image-text** on Douyin, Xiaohongshu, WeChat Channels, TikTok and X, and
**articles (columns)** on Douyin, Xiaohongshu, X and Bilibili. Publishing forms follow each destination's options;
review the media, account and copy before submitting, then track the result.
[Publishing](https://mosael.com/en/docs/guides/publishing) · [Browser profiles](https://mosael.com/en/docs/guides/browser-pool)

### Plugins and the Chrome companion

ComfyUI, object storage, MinerU document parsing and the PoseAtlas reference library ship with the app; Blender, Manim, Remotion, TikHub, Baidu Netdisk
and more are in the [plugin market](https://mosael.com/en/plugins). Plugins connect local scripts or MCP servers to the
agent and workflows. The Chrome video companion reads transcripts in the side panel, translates and imports media.
[Using plugins](https://mosael.com/en/docs/guides/plugins) · [Writing a plugin](https://mosael.com/en/docs/guides/writing-plugins) · [Chrome companion](browser-extension/README.md)

### AI-generated content labels

When an export contains AI-generated or AI-altered content, Mosael always writes the standard implicit AIGC label into
the file. A visible "AI-generated" mark at the head and in a corner is off by default — turning it on is your call and
is stated in the export dialog, in line with China's rules on labelling synthetic content.

## Supported models and providers

Use **Manage API keys** or **Open console** where available to create a key with the provider. Supported subscriptions
also offer sign-in. Your own connections are billed by the provider. **Mosael Cloud** has a separate catalog and uses
credits. Availability varies by account and region. See [Model connections](https://mosael.com/en/docs/guides/providers)
for model IDs, input limits and setup instructions.

| Capability | Providers |
| --- | --- |
| Video | Volcengine Ark (Seedance), Kuaishou Kling, Google (Gemini Omni), Alibaba Bailian (Wan), MiniMax H3, Evolink (including Hailuo), fal.ai and Replicate (Kling 3 text-to-video) |
| Image | OpenAI (GPT Image), Volcengine Ark (Seedream), Alibaba Bailian (Qwen Image), Google (Nano Banana generation and single-image editing), fal.ai (FLUX.2 Klein), Replicate and Black Forest Labs (FLUX.3.1 Image), Evolink, supported OpenAI-compatible image endpoints |
| Talking photo & lip-sync | Volcengine Jimeng (OmniHuman), Kling, HeyGen, Hedra, Alibaba Bailian (Wan s2v, videoretalk) |
| Music & sound | Google (Lyria), Evolink (Suno), Stability AI (Stable Audio 2.5 and 3), fal.ai (Stable Audio 2.5 and ElevenLabs effects), Replicate (Stable Audio 2.5), Kling audio, Alibaba Fun-Music, Volcengine AI music |
| Speech & voice | Local cloning (Qwen3-TTS Base 0.6B / 1.7B, F5-TTS), Qwen3-TTS CustomVoice presets, Alibaba Bailian (CosyVoice), Edge, ElevenLabs, MiniMax Speech, SiliconFlow (CosyVoice2), OpenAI, Volcengine TTS and podcast |
| Transcription | FunASR, sherpa-onnx, WhisperX (local) |
| Chat & agent | DeepSeek, Kimi, Alibaba Bailian (Qwen), Volcengine Ark, MiniMax, OpenAI, Google Gemini, OpenRouter, OpenAI-compatible endpoints, plus 26 chat presets including GLM, Groq, Mistral AI, Azure OpenAI and Cloudflare Workers AI |
| Self-hosted chat | Ollama, LM Studio and vLLM are among those presets. A key is optional if the server allows unauthenticated access |
| Sign-in | Claude Pro/Max, ChatGPT Plus/Pro, Kimi Code, GitHub Copilot, xAI and OpenRouter |
| Your own GPU | Any ComfyUI server on this computer or your LAN |

## How Mosael fits next to the tools you know

| If you use… | Where Mosael fits |
| --- | --- |
| CapCut / Jianying | Mosael has a multi-track editor, transcript editing, subtitles and voice-over, keeps projects on your computer and uses your own AI accounts. If you depend on CapCut's templates, stickers and music library, keep CapCut for that. |
| ComfyUI's own interface | Mosael connects to your ComfyUI rather than replacing it: saved workflows become models and tools next to cloud models, the editor and automation, and ComfyUI's interface keeps working. |
| Cloud ComfyUI platforms such as RunningHub | Mosael runs workflows on your own ComfyUI and GPU; there is no hosted compute or credit system. |
| Separate generation, voice and subtitle sites | One project holds the generations, the timeline, the voices and the subtitles, and workflows chain the steps. |

## FAQ

**Is Mosael free?** Downloading it and using it for personal, non-commercial work is free. AI models are billed by the
providers you connect, at their own prices. Commercial use requires written permission from the author; the
[LICENSE](LICENSE) is authoritative. For a commercial license, email [1142704468@qq.com](mailto:1142704468@qq.com).

**Is Mosael open source?** The source code is public here, so you can read it, learn from it and build it locally, but
it is released under a proprietary license, not an open-source one: commercial use and redistribution are not allowed
without permission.

**Do I need a GPU?** Not for Mosael itself. Cloud models run on the provider's servers and ComfyUI runs on whichever
machine you connect. Local transcription, voice cloning and voice separation run on your computer after their models
are downloaded; keep 10 GB or more of disk space free for them.

**Does Mosael upload my videos?** Projects and media stay on your computer by default. A cloud model call sends that
run's inputs to the provider you chose (some providers only accept public links, so files go to object storage you
configure first); URL downloads, online tools and publishing also use the network. With a team server, shared data
lives on that server.

**Which systems are supported?** macOS on Apple silicon and Windows 10/11 x64. There is no Linux installer.

## Documentation

Complete user guides live at **[mosael.com](https://mosael.com)**; their source is under
`website/content/docs/`. Implementation references in this repository:

| Document | Covers |
| --- | --- |
| [CHANGELOG.md](CHANGELOG.md) | User-visible changes by release |
| [docs/3D_SCENES.md](docs/3D_SCENES.md) | 3D scene data shape, the geometry contract shared by three renderers, and the agent's scene/Blender tools |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Bootstrap, domain boundaries, data model, and key conventions |
| [docs/PUBLISHING.md](docs/PUBLISHING.md) | Publishing matrix, embedded browser, worker protocol, and troubleshooting |
| [docs/MCP.md](docs/MCP.md) | Agent tools and confirmation cards |
| [docs/AGENT_PERMISSION_MODES.md](docs/AGENT_PERMISSION_MODES.md) | Agent permission modes |
| [docs/PERMISSION_MODEL.md](docs/PERMISSION_MODEL.md) | Three principals and authorization decisions |
| [docs/PLUGIN_MANIFEST.md](docs/PLUGIN_MANIFEST.md) | Plugin manifest and permissions |
| [docs/PLUGIN_ARCHITECTURE.md](docs/PLUGIN_ARCHITECTURE.md) | Plugin packaging, instances, and capability injection |
| [docs/CONVENTIONS.md](docs/CONVENTIONS.md) | Coding conventions and architectural ratchets |
| [docs/PROCESS_STATE.md](docs/PROCESS_STATE.md) | In-process state, what a restart loses, and what blocks a second backend process |
| [docs/MAINTENANCE_HOTSPOTS.md](docs/MAINTENANCE_HOTSPOTS.md) | High-risk areas and required verification |
| [browser-extension/README.md](browser-extension/README.md) | Chrome Side Panel extension setup, usage, and permissions |
| [docs/adr/](docs/adr/) | Architecture decision records |

## Local development

### Requirements

- Node.js 24+
- pnpm
- Python 3.14 and [uv](https://docs.astral.sh/uv/)
- FFmpeg 8.1+ with ffprobe (required by media import, preview, export, and the complete media test suite)

Install dependencies:

```bash
pnpm install
pnpm --dir website install   # website/ is its own pnpm workspace
cd backend && uv sync && cd ..
(cd backend && uv run playwright install --only-shell chromium)   # the headless browser that draws exported films
pnpm fetch:tts-python   # the interpreter local engines' environments are built with — same one the app ships
```

Browser development mode with frontend hot reload:

```bash
# Terminal 1: backend (unlocks the data directory's key from the system keychain when needed)
pnpm dev:backend

# Terminal 2: frontend
cd frontend && pnpm dev
```

Open `http://localhost:5173`. Electron-only capabilities such as the embedded publishing browser,
system tray, and file associations require desktop mode:

```bash
pnpm dev
```

The desktop command starts Vite, the publishing bundle watcher, and Electron together. When what the main
process loaded (`electron/main.cjs`, the preload and the bundles) changes, the running process still has the old
code: a notice at the bottom says the main process code was updated, and **Restart** relaunches only Electron while
Vite and the backend keep running (the browser session's top bar shows a restart badge too). The main-window DevTools
shortcut on macOS is `Cmd+Option+I`.

**To run alongside the installed app, use `pnpm dev:isolated` from the repository root.** The dev app uses
`~/.mosael-dev`, a separate Electron profile and backend port 8801. The installed app keeps `~/.mosael` and port 8800.
Vite still uses 5173. If 8801 is busy, run `MOSAEL_BACKEND_PORT=8833 pnpm dev:isolated`. Scope any local
[Cloud override](docs/CLOUD_ACCOUNTS.md) to the dev process.

A data directory owns its master-key identity in `secret.key.owner`; the dev launcher reads that identity before
unlocking `secret.key.sealed`, so `~/.mosael` and `~/.mosael-dev` do not fight over one keychain item. Do not run raw
`uvicorn` against a sealed data directory without `MOSAEL_SECRET_KEY`, and do not point a packaged build at a directory
owned by the dev identity.

For a separate, isolated stack (its own backend on another port, `MOSAEL_DATA_DIR` pointing at a scratch directory),
start Vite with the backend address so the very first page load talks to it:

```bash
cd frontend && VITE_MOSAEL_API_URL=http://127.0.0.1:8833 pnpm exec vite --host 127.0.0.1 --port 5291 --strictPort
```

A dev server on any port other than 5173 without this variable no longer falls back to 8800; it can't connect and
says why in the console. `vite build` reads the variable too; release builds don't set it and keep using 8800.

### Tests and checks

The same steps as CI ([`.github/workflows/tests.yml`](.github/workflows/tests.yml), which runs them as parallel jobs: the quick checks, the frontend, the backend, MosaelCloud and `packages/mosael-formats`) — keep the two in sync:

```bash
pnpm lint                                   # leftover merge-conflict markers + oxlint (frontend, website) + ruff (backend, cloud, packages/mosael-formats)
(cd backend && uv run --frozen python -m pytest -q tests/test_contract_coverage_ratchet.py)  # contracts/coverage.json
pnpm --dir frontend build                   # tsc --noEmit + vite build; the backend's burned-in text tests render with this dist
(cd backend && uv run --frozen python -m pytest -q)
(cd cloud && uv run --frozen python -m pytest -q)  # MosaelCloud: the account service, its own uv project
pnpm --dir frontend exec vitest run
uv run --project backend --frozen python backend/scripts/export_openapi.py --check && pnpm gen:api   # then: git diff frontend/src/api/generated/schema.d.ts
pnpm --dir agent-sidecar typecheck && pnpm --dir agent-sidecar build && pnpm --dir agent-sidecar test
pnpm typecheck:electron
pnpm --dir browser-extension test && pnpm --dir browser-extension typecheck && pnpm build:extension
pnpm --dir website test && pnpm --dir website build
pnpm test:scripts                           # release tooling (download page, R2 publish, platform-smoke, release CI, TTS interpreter manifest + sha256) via node:test
python3 scripts/sync-ratchet-docs.py --check
xvfb-run -a ./node_modules/.bin/electron --no-sandbox test/differential-update.smoke.cjs  # Linux CI; needs xvfb
```

Run checks from the repository root. Locally it is enough to run `pnpm lint` plus the lines for what you changed; CI runs all of them.
Current results are recorded in [GitHub Actions](https://github.com/Alndaly/Mosael/actions); test counts change as the project grows.
A daily run ([`chaos.yml`](.github/workflows/chaos.yml)) repeats the gate in shuffled order with randomly delayed thread starts,
to catch tests that only pass by luck — see 「测试里怎么等」(how tests wait) in [docs/CONVENTIONS.md](docs/CONVENTIONS.md).

The backend suite runs in parallel by default ([pytest-xdist](https://pytest-xdist.readthedocs.io/), one worker per
CPU core, each with its own throwaway data directory). Naming a file or a single test runs it serially in one process,
so `print`, `-s` and `--pdb` behave as usual:

```bash
(cd backend && uv run --frozen python -m pytest tests/test_feishu.py::test_follow_parent_读完就退)
(cd backend && uv run --frozen python -m pytest -q -n 0)   # the whole suite, serially
```

### Common issues

Electron install script did not run:

```bash
pnpm rebuild electron
```

The virtual environment reports `bad interpreter` after the repository was moved:

```bash
cd backend && uv venv --clear && uv sync --frozen
```

## Building and releasing

```bash
pnpm build:mac   # build an unpacked macOS app
pnpm dist:mac    # build a macOS DMG
```

| Command | Output |
| --- | --- |
| `pnpm build:frontend` | `frontend/dist` |
| `pnpm build:browser` | `electron/browser.bundle.cjs` |
| `pnpm build:system` | `electron/system.bundle.cjs` |
| `pnpm build:preload` | `electron/preload.bundle.cjs` |
| `pnpm build:sidecar` | `agent-sidecar/dist/sidecar.cjs` |
| `pnpm build:extension` | `browser-extension/dist` |
| `pnpm fetch:tts-python` | Standalone CPython used for voice cloning |
| `pnpm fetch:film-browser` | Headless Chromium that draws exported films (`build/film-browser`) |
| `pnpm build:backend` | `backend/dist/mosael-backend` |

A release updates the root `package.json` and tag together:

```bash
VERSION=x.y.z
npm pkg set version="$VERSION"
git commit -am "chore(release): v$VERSION"
git tag -a "v$VERSION" -m "Mosael v$VERSION"
git push origin main "v$VERSION"
```

`.github/workflows/release.yml` validates the backend, frontend, browser extension, and website before
creating a draft Release. It then builds the macOS DMG, Windows NSIS installer, Chrome extension, and
plugin zip files. A stable tag is promoted to Latest only after both desktop packages pass packaging and
database-upgrade smoke tests. A tag containing a prerelease suffix, such as `v1.0.0-beta1`, is published as
a GitHub prerelease and does not replace the latest stable version. Manually dispatching the workflow
produces artifacts only and does not publish a version.

Packaged builds check the latest stable Release and prompt when an update is available. Prereleases must be
downloaded explicitly from GitHub Releases. The macOS release pipeline requires Developer ID signing and Apple notarization. Updates still prompt for
download and installation. See [macOS signing and Touch ID](docs/MACOS_SIGNING.md) for release setup.

## Data and logs

| Location | Contents |
| --- | --- |
| `~/.mosael/mosael.db` | Main SQLite database |
| `~/.mosael/media/` | Imported, generated, and exported media |
| `<userData>/logs/backend.log` | Packaged backend log |
| `<userData>/logs/publisher.log` | Publishing executor log |
| `<userData>/Partitions/` | Persistent browser profiles |
| `<userData>/custom.css` | Custom CSS from Settings → Appearance |

On macOS, `<userData>` is `~/Library/Application Support/Mosael`; on Windows it is
`%APPDATA%\Mosael`. The app displays resolved paths for dynamic locations such as plugins.

## Repository layout

```text
backend/          FastAPI, SQLAlchemy, domain services, and pytest
cloud/            MosaelCloud account service (its own uv project)
packages/         mosael-formats shared manifest and version formats
frontend/         React 19, Vite, TypeScript, Tailwind v4, and Radix/shadcn
electron/         Main process, preload, publishing, and system-integration bundles
agent-sidecar/    Agent runtime
browser-extension/ Chrome Side Panel video companion
contracts/        Executable contract corpus shared across implementations
plugins/          Plugin examples and manifests
website/          The mosael.com documentation site
docs/             Architecture, permissions, publishing, and ADRs
scripts/          Build and documentation-sync scripts
```

## Teams and remote backends

The app connects to the local backend by default. To use a team server, choose **Backend server ·
switch** before signing in, enter the address, run the health probe, and reload. Settings → Backend
exposes the same entry point. Browser profiles remain bound to the machine that created them
and do not migrate automatically with SQLite data.

Google and Apple sign-in are optional and configured in `backend/.env`:

```dotenv
MOSAEL_GOOGLE_CLIENT_ID=...
MOSAEL_GOOGLE_CLIENT_SECRET=...
MOSAEL_APPLE_CLIENT_ID=...
MOSAEL_APPLE_CLIENT_SECRET=...
MOSAEL_OAUTH_REDIRECT_BASE=...
```

## License

Mosael is **source-available, not open source**. The code is public, but all rights are reserved: you may view it and
build and run it locally for evaluation, learning and personal non-commercial use; commercial use and redistribution
require written permission. See [LICENSE](LICENSE). For commercial licensing, email [1142704468@qq.com](mailto:1142704468@qq.com), or reach the maker
through the [contact page](https://mosael.com/en/docs/about/contact#commercial-licensing) (WeChat) or [KindaHuaX on X](https://x.com/KindaHuaX).

Screenshots and recordings use isolated demo data; capture dates, source revisions and media credits are documented in
[the media guide](docs/media/README.md).
