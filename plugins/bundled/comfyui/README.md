# ComfyUI

Connects a ComfyUI server (on this machine or another machine on your LAN) to Mosael. **It ships with Mosael**: once
Mosael is installed it is already on the Plugins page, so there is nothing to find in the marketplace.
One connection brings two things: **models** (every saved workflow is an image / video generation model) and **tools**
(used directly by the agent and by workflows).

## Connecting

1. Plugins page → ComfyUI → "New connection", and fill in the server URL (`http://127.0.0.1:8188` by default on this
   machine). If it sits behind a reverse proxy with login or behind ComfyUI-Login, put `user:password` (Basic) or a
   token (Bearer) into the "Access credential" credential; it is sent on both HTTP and WebSocket requests.
2. Grant the permissions it asks for and turn the connection on (it declares nine):
   - `network:comfyui`: talk to this ComfyUI;
   - `network:huggingface`, `network:civitai`, `network:modelscope`: the model library looks up links and downloads
     models from these sites;
   - `network:github`, `network:pypi`, `network:pytorch` (1.15.0): when Mosael installs a local ComfyUI it downloads the
     ComfyUI source and pysssss (GitHub), the dependencies (PyPI) and the CUDA build of PyTorch (the PyTorch source); "Add
     pysssss" for your own install also downloads from GitHub;
   - `network:comfy-registry` (1.17.0): the workbench Assistant searches for node packs and analyses one before you
     install it on the official Comfy registry (`api.comfy.org`, read only);
   - `filesystem:write`: when ComfyUI runs on the same computer as Mosael, downloaded models are written into its
     models folder.

   **Upgrading from an older version**: an upgraded connection is **paused** until you grant the new ones:
   `network:comfy-registry` (1.17.0) when coming from 1.16, plus three more (`network:github`, `network:pypi`,
   `network:pytorch`, 1.15.0) when coming from 1.14, plus `network:modelscope`
   (1.10.0) when coming from 1.9, plus four more when coming from 1.8 or earlier. The top of the
   connection card lists them, and "Grant these N" resumes it right away; earlier grants are kept. The plugin list marks
   it "Needs permission".
3. **Every workflow saved** in that ComfyUI shows up as a model in the model pickers of AI Studio, boards and the
   workflow "AI generate" node. A newly saved workflow appears within a minute (the host asks for the list's fingerprint
   once a minute); if you can't wait, click "Refresh models" on the Plugins page.

For several servers, create several connections; each brings its own set of models.

**When it can't connect** (1.9.2), the first line of the error only says what to do — "Can't reach this ComfyUI. Make
sure it is running and the URL is right"; the URL and the raw reason (`[Errno 61] Connection refused` and the like) are
on the next line, which Mosael puts under "Details" or in a hover note.
Since 1.12.1 the plugin hands Mosael the failure reason in both Chinese and English, so the reason on the connection
card follows the interface language you are reading in, even when the refresh happened in the other language or in the
background (at startup, or when the workflow list changed).

## How a workflow becomes a model

| In the workflow | In Mosael |
| --- | --- |
| Nodes upstream of a sampler / guider that encode a prompt (CLIPTextEncode and its Flux and SDXL variants, conditioning nodes that carry the prompt on their own `prompt` like MiniMax H3, a text node wired into one of those) | Prompt and negative prompt |
| Without a sampler ComfyUI knows (partner API nodes: MiniMax / Hailuo, Kling, Veo…; packs with their own sampler such as WanVideoWrapper): a **multiline** `prompt` / `prompt_text` / `positive_prompt` on a node wired into an output (1.6.0) | Prompt; a `negative_prompt` on the same node is the negative prompt |
| The sampler's seed, RandomNoise's noise_seed | "Seed" (random on every run when left empty) |
| Width and height of the node that creates the canvas (EmptyLatentImage, the Wan / Hunyuan video latent nodes…) | "Size" (the workflow's own size when not set; that size and a few common ones are only suggestions: any width x height is accepted, each side rounded to the nearest multiple of 8 and at least 16, the same rule as the tool's width and height, 1.7.0) |
| The canvas node's batch_size | How many images one run makes, **as the workflow is saved**: a saved 4 makes 4 per run (since 1.12.3 the count no longer overwrites it) |
| An image workflow with a seed (with or without a canvas) | "Runs" (the parameter key is still `num_images`; up to 4, 1 when not set, 1.12.3): the plugin **submits it N times**, one after another, each run as the workflow is saved with a new seed (counting up from the given seed, or random when none is given); every output carries its run's seed (the generation record / the tool's `seeds`). What comes back is runs × images per run. Cancelling stops the run in progress and submits no more; when one run fails, what came out is still returned with a note saying how many of N runs came out and why the others didn't; after a Mosael restart it waits for the run in progress and then runs the rest. The form labels this field "Runs" and says below it how many images one run makes and how many this makes in total. A graph without a seed (upscaling) makes the same image every run, so it has no such field; neither do video graphs |
| The save nodes of that kind (the preview nodes when nothing is saved) | How many images one run returns (`outputs_per_run` = the batch each default output node receives, summed, counting 1 where the batch can't be told; the host multiplies it by the runs and lays out that many placeholders up front); with more than one, the parameters get a "Results from" choice (node titles): pick one to get only its output, and the other save nodes don't run (1.6.0); each choice's images per run are in `x-outputs-per-run`. "All" by default; "Final result" when some previews are an intermediate step or a control image (1.12.2, see below) |
| Any other tunable literal input | An entry in the parameter form: known inputs get plain names (`labels.py`: sampler, steps, LoRA…), and only on a name clash do they carry the node name or "2nd KSampler"; unknown ones are called "node name · ComfyUI's name for the input"; entries that still clash (several nodes with the same title) each end with the node number, e.g. "#730", matching the number on the canvas; the common ones come first and the rest (plus anything ComfyUI marks `advanced`) go under "Advanced", and inputs ComfyUI marks `hidden` are not listed; the raw "node · input name" is in the description |
| LoadImage nodes | Reference images; in a video graph, the ones wired to `start_image` / `first_frame` / `start_frame` / `first_frame_image`… are the first frame, `end_image` / `last_frame` / `end_frame`… the last frame (also when the image is resized or cropped first; an image-to-video graph's first frame is required, 1.6.1; an image wired to the `image` of `MiniMaxH3AddGuide` with `frame_idx` 0 is the first frame too, a negative index the last frame, anything in between stays a reference image, 1.28.0); when a role has several loader nodes (or a node is named), each slot is named in order (the node's title, or a node name plus number such as "Load Image #10" when unnamed) and the AI workbench, boards and workflow nodes show it (1.13.0) |
| LoadImageMask, or a LoadImage whose mask output is the only one used | Mask (`mask`) |
| LoadVideo / VHS_LoadVideo | The video to edit (`source_video`, mode `video-edit`); one anchored at frame 0 of `MiniMaxH3AddGuide` is the clip to extend (`first_clip`, mode `video-extend`, see the `minimax_h3_continue` example in ComfyUI-Mosael-Plugins); one wired to a **reference** input such as `ref_videos.*` is a reference video |
| LoadAudio / VHS_LoadAudioUpload | Driving audio (video graphs) / reference audio; one wired to a reference input is reference audio. A video graph taking **exactly one portrait (first frame or reference image) + one driving audio**, nothing else, and not loading a saved latent from a previous segment also declares the `speech-to-video` mode (talking photo), so an asset's "Make it speak" and the digital-human nodes can pick it (1.26.1) |
| A video output node (VHS_VideoCombine, SaveVideo…; CreateVideo only assembles frames for the next node and doesn't count) | This is a video model |

A graph with neither a prompt nor a canvas (upscaling, background removal): an image is required and the only mode is
`image-to-image`. Inputs that belong to the ComfyUI side, such as the file name prefix, are not listed.

Only the part of the graph ComfyUI **actually runs** counts (1.6.1): the output nodes that can run and everything
upstream of them. A dangling canvas node is not a "size" or "images" control, a loader whose downstream is all bypassed
is not an input, and a preview cut off by a muted node upstream is not counted in "outputs per run"; frontend-only
virtual nodes such as rgthree's Relay / Repeater are left out.

**A preview that only shows a preprocessor result is not an output** (1.7.0): when the graph has a decoder (a class name
containing `Decode`: VAEDecode, VAEDecodeTiled, WanVideoDecode…, i.e. the graph generates something) and a PreviewImage /
PreviewAudio has no decoder anywhere upstream, it is looking at an image a LoadImage read, or at what a preprocessor
(OpenPose skeleton, Canny lineart, depth map) computed from it; sampling played no part. It is not an output and doesn't
run, and the preprocessing branch feeding only it (with its loader) drops out too. Only the wiring decides, never node
titles; a graph with no decoder at all (upscaling, background removal, partner API nodes) keeps its previews.

**Only the final result comes back by default** (1.12.2): in a workflow that only has preview nodes and contains a
decoder, "Results from" defaults to "Final result (node title)", so only the last result node comes back (the last one
of each branch when there are several), with as many images per run as the batch it receives. Two kinds of preview are
not the final result, and the choice marks them:

- **Intermediate**: what a preview shows is **worked on further** and becomes another output's image: the first
  pass of a two-pass workflow (latent upscale, or pixel upscale and re-sample), the image before a face detailer
  (FaceDetailer) or an upscale model, an image used as an IP-Adapter reference, a control image fed to ControlNet.
  For a decoded image, a second pass sampling the same latent counts too; decoding the same latent again with
  another decoder doesn't (it still shows the same pass).
- **Control images and masks**: what a ControlNet preprocessor (comfyui_controlnet_aux, category
  `ControlNet Preprocessors` in object_info) computes — skeleton, depth map, lineart; MeshGraphormer's hand depth
  map is all black when it finds no hand — and a mask (`MASK`) drawn as an image. They are never the result and never
  turn the finished image into an intermediate one: a mask or depth map computed from the finished image just to look
  at leaves the finished image as the result.

Only the wiring and the node definitions (category, socket types) decide, never node titles. Intermediate and
auxiliary previews don't run by default; pick "All" to get every one, or pick one node. The catalog's
`outputs_per_run` is the count for the default, and a request without "Results from" (AI Studio only sends the
parameters you changed, agents, workflow nodes) returns by the same rule, so placeholders and "N×" match what comes
back. **Save nodes are never narrowed down** (the workflow author asked to keep them, first pass included), and saved
files still win over previews; a graph with no decoder at all (upscaling, preprocessing tools, partner API nodes) is
left alone. The workflow tool ("Workflow · name") still returns every output node as-is.

There is one more model: **Built-in text-to-image** (when the server has at least one checkpoint). The "API template"
(an "Export (API)" JSON pasted into the connection as a model) was removed in 1.17.0: for a workflow the converter can't
read, import the exported API-format JSON into the workflow library — it is converted to UI format on import and becomes
an ordinary saved workflow. On upgrade the host's migration drops that field from stored connection configs.

## Tools

**One tool per entry** (`wf_<id>`, a form's entry `wf_<id>_<form id>`, "Workflow · name", see `tools/tooling.py`; entries are
explained under "Forms are entries of a workflow" below): the plugin reports them to the host in
`op: tools` (host capability `tools`, claimed by the same `comfyui_generation` as `generation`), and derives inputs and
outputs from that graph: the prompts, every node that loads an asset (`image_10`, `mask_11`, `video_1`…), every tunable
parameter (`steps_3`…, the same names as the generation parameters), and seed / size / runs (advanced; the input key is still `num_images`, one run by default, meaning the same as in
generation: each run as the workflow is saved, with a new seed, 1.12.3). Outputs
follow the output nodes (`image_9`, `text_40`…), plus `asset_id` / `asset_ids` / `texts` / `summary` / `prompt_id` for
wiring workflows (declared as `wiring_outputs`: on a board only each output node's own result lands, `board_outputs`).
**An output node's port carries everything that node produced** (1.17.0): one file is that asset id, a batch (`batch_size` 2,
several runs) is the ordered list of ids, so a batch-of-2 workflow shows both images on that port, on the node and on a
board; `asset_id` ("First output") stays the single first one for steps that take one asset.
The tool's id comes from the id ComfyUI writes into the workflow file (stable across renames and moves between folders),
falling back to a hash of the path; the built-in text-to-image is `wf_builtin_txt2img`. A form's entry is the full
workflow's tool name plus `_<form id>` (1.20.0). **Its label is the same name as in the model picker**: "Workflow · " plus
the form's title for a form's entry, plus the file name for the full workflow; which workflow it comes from is in `group`,
which the host shows as a second line (1.20.0). Renaming the title changes only the label, never the id. For a workflow
with a form, the full workflow's tool carries `agent: false`: it stays out of the agent's tool list (the form is the
version made for others), while workflow nodes, boards and the Plugins page still have it (1.20.0).
**Each tool says which workflow it runs** (1.19.0): it also reports `workflow: {path, name}` (the path in the workflow
library, `builtin:txt2img` for the built-in text-to-image; the same name as in the model picker — a workflow's entries
share the `path` and each has its own `name`). Mosael's workbench uses it to hand the agent only the workflows that
matter this turn (the one on the canvas, those used or named in the conversation); the agent reaches the others by
listing workflows and running one by path. Inputs are unchanged, and nothing changes on workflow nodes or boards. The
version is part of the catalog fingerprint, so the tool list reloads itself after the upgrade.

**A graph that is the same thing as a generation model declares `mirrors`**: the tool of every workflow in the model
catalog (one that returns files, `graph.media_outputs`) carries `{"generation_model": <model id>, "kind": …}` and a
mapping from its inputs to the generation form (prompts, asset roles, the alpha mask → `mask`, parameter keys like
`steps_3` → `3.steps`; width and height don't map). Using that, the host keeps only the generation entry on boards (the
model picker of image / video cells): the "…" menu no longer lists "Workflow · name", and stored tool cells are rewritten
into generation cells; workflows and the agent keep the tool (what it does on top — returning every output node, text
shown by a node, previews — stays there). Since 1.6.0 graphs with several save nodes (generation has "Results from") and
graphs that use LoadImage's alpha as a mask (the model has a mask slot) declare it too; 1.5.x only declared it for "one
saved output node, no text, no alpha mask", so a graph with two save nodes had two entries on boards. **A graph that only
returns text (tagging, prompt extraction) is not in the model catalog**; it is only a tool and stays an ability of a
cell on boards.

There used to be a generic `run_workflow` (run by id, with a fixed table of inputs): it didn't know which graph it would
run, yet its form asked people to fill in parameters, so it was removed in 1.4.0. Every kind of graph it could run now
has its own tool above; each of those tools carries `replaces`, which the host uses to rewrite stored `run_workflow`
nodes and board tool cells (`values` keyed by node id or by node title are both accepted; cells that have no place in
the new tool are dropped and recorded in the revision notes).

The fixed ones:

| Tool | Read-only | Streaming | On by default | What it does |
| --- | --- | --- | --- | --- |
| `list_workflows` | ✓ | | ✓ | What each workflow takes (which node loads which kind of asset), what can be tuned, what it outputs, its `features` (upscale / inpaint / img2img / remove-background / …) and the tool that runs it (`tool`); workflows that can't be converted are listed too, with the reason; non-.json files in the workflows folder (a zip archive, say) are listed with why they can't be used (1.6.1) |
| `import_outputs` | | ✓ | ✓ | Imports outputs from the history into the asset library, by task id (optionally waiting `wait_seconds`) or the most recent `last` runs. The task id is declared as `format: "external_id"`: it fetches things by their ComfyUI number rather than transforming content, so it is used in workflows and chat and not on boards |
| `server_status` | ✓ | | ✓ | Version, GPU and free VRAM, RAM, queue |
| `list_models` | ✓ | | ✓ | Model files under `/models`; on older versions without that endpoint, the loader nodes' dropdowns |
| `interrupt` | | | ✓ | Stops what is running; with a `prompt_id`, only that one |
| `clear_queue` | | | | Clears queued tasks (other people's too) |
| `free_memory` | | | | `/free`: unloads models and frees VRAM |

A workflow tool runs for at most 30 minutes per call (`timeout_seconds: 1800`) and returns **all** outputs (`artifacts`,
which the host turns into `assets` / `asset_ids`), text outputs and a per-node summary. It occupies the GPU, so it is
marked `effects: "paid"`: when the agent calls it, a confirmation card opens first, and once approved it runs in the
background without holding up that agent call. Longer jobs go through generation (6 hours, with receipts, and waiting
can resume).

## Model library (1.8.0)

The connection's **Model library** on the Plugins page: every model file on this ComfyUI, with its folders down the left, a
base-model filter and search. Files with a preview (a png / jpg / webp of the same name, or a cover inside the
safetensors) show it; the others get a per-folder placeholder. Open one for its full metadata, trigger words and the
workflows that use it. See ADR 0034 in the Mosael repository for the decisions.

**How the base model is recognised** (the interface says which source it came from; the rules live in
`tools/families.py`, the weight-structure table in `tools/weights.py`):

1. **Metadata**: `ss_base_model_version` in the file header (written by kohya's training scripts; the most specific).
   For base models the training script doesn't know (anima and krea2, seen on a real server) it is written as is while
   `modelspec.architecture` defaults to `stable-diffusion-v1`, so it is read first; otherwise `modelspec.architecture`;
   with neither, old kohya LoRAs (with `ss_network_*`) only carry `ss_v2`: `False` means SD 1, `True` SD 2. Values are
   normalized to family names (`anima` → Anima, `krea2` → Krea 2, `qwen_image_2` → Qwen-Image 2);
2. **Weight structure** (shown as "recognized from the weights"): merged checkpoints and many LoRAs have no metadata at
   all, but the tensor names and shapes in the header give the network away. SD 1 / SD 2 / SDXL differ in the text width
   their cross-attention takes (768 / 1024 / 2048), Flux has double_blocks / single_blocks, Flux.2 shares one
   modulation, Krea 2's attention has a gate, Anima carries an llm_adapter, Wan's blocks hold `self_attn.q` and
   `ffn.0`, Z-Image and Lumina share a layout at different widths (3840 / 2304)… LoRAs copy their base model's layer
   names, in kohya, diffusers / peft, ComfyUI and LyCORIS spellings alike; GGUF files are read through their tensor
   table, falling back to `general.architecture`. When the metadata agrees (the same, or narrower: the weights only
   tell SDXL, the metadata says Pony) the metadata is used; **when it names a different architecture the weights win**
   (a real Flux LoRA claims sd_1.5). What can't be told apart is said less precisely: Wan 14B is the same network in 2.1
   and 2.2, so it is just Wan; diffusers-style AuraFlow (Pony V7's architecture) LoRAs also have
   single_transformer_blocks and are told apart from Flux;
3. once it is SDXL / Wan / Flux / AuraFlow, the training base model (`ss_sd_model_name`; Civitai's on-site trainer
   writes the base model's version number, and the official Illustrious, Pony and NoobAI versions are known), the
   title, then the file name narrow it: illustrious / `IL` / `ILL` → Illustrious, noob → NoobAI, pony → Pony,
   `wan2.2` / high noise / low noise → Wan 2.2, kontext → Flux Kontext, kolors → Kolors, pony v7 → Pony V7;
4. otherwise keywords in the **file name** (including subfolders, with camelCase split, so the XL and il in
   `novaAnimeXL_ilV160` count as words): `illustrious` / a standalone `IL` → Illustrious, `noob` → NoobAI, `pony` →
   Pony, `kontext` → Flux Kontext, `flux` → Flux, `krea2` → Krea 2, a standalone `anima` → Anima (not animagine),
   `minimax_h3` → MiniMax H3, `qwen_image_2` / `qwen21` → Qwen-Image 2, `qwen` → Qwen-Image, `kolors` → Kolors,
   `wan2.2` → Wan 2.2,
   `wan2.1` → Wan 2.1, `z_image` / a standalone `ZIT` → Z-Image, `hunyuan_video` → HunyuanVideo, `ltx` → LTX-Video,
   `sdxl` / a standalone `xl` → SDXL, `sd15` / `v1-5` → SD 1.5, and so on. Names are only read in folders holding things
   made for a base model (checkpoints, loras, diffusion_models, controlnet, embeddings, vae…);
5. values written in the metadata but in no table, with weights that say nothing either, are shown as they are; with
   nothing to go on it stays empty ("Unknown base model");
6. files in CLIP vision, upscaler and super-resolution (including VOSR 2.0's `vosr2`) and detection /
   segmentation folders aren't made for one base model:
   they are not guessed and are marked "Not applicable" (`family_source` is `not_applicable`), apart from "unknown".
7. **Text encoders** (`text_encoders`, `clip`, `clip_gguf`, `t5`) aren't made for one base model either — T5-XXL serves Flux,
   SD 3 and HiDream; a file called qwen3vl_4b goes with Krea 2, not Qwen-Image — so the base model still doesn't apply, but the
   library says **which encoder it is and which base models it's often paired with** (1.17.0, rules in `tools/encoders.py`;
   each file gets `encoder: {kind, label, source, pairs}`):
   - **Which encoder, from the weights** (like ComfyUI, whose CLIPLoader first works out which encoder a file holds): CLIP by the
     number of text-tower layers (L 12, H 24, G 32); the T5 family by width, feed-forward width, whether the feed-forward is
     gated and whether every block carries a relative-position bias — which tells T5-XXL from UMT5-XXL and Pile-T5-XL
     (AuraFlow) from mT5-XL; decoder-only language models by family (Gemma, Qwen2.5-VL, Qwen3, Qwen3-VL, Qwen3.5,
     Llama / Mistral), width and layer count, looking only at tensors quantisation can't reshape, so fp8 / int8 / nvfp4 files
     work too. A GGUF by `general.architecture` and the width and vocabulary size in its key-values, reading only the first
     segment (the vocabulary itself follows and runs to megabytes). These files don't name their type in their metadata, so the
     order is weights, then file name: only when the header can't be read or recognised is the type guessed from the name
     (`clip_l`, `t5xxl`, `umt5_xxl`, `qwen_3_4b`, `qwen3vl_8b`…, marked "guessed from the file name, may be wrong"); unknown
     stays unknown;
   - **Often paired with** follows ComfyUI's own loading rules (0.39.0's `load_text_encoder_state_dicts` and the `type`
     options of CLIPLoader / DualCLIPLoader / TripleCLIPLoader / QuadrupleCLIPLoader), listing only base models Mosael knows as
     families, with the same names as above: T5-XXL → Flux, SD 3, HiDream, LTX-Video, Flux Kontext, Chroma; CLIP-L → SDXL,
     SD 1.5, Flux, SD 3, HiDream, HunyuanVideo…; CLIP-G → SDXL, SD 3, HiDream; UMT5-XXL → Wan; Qwen2.5-VL 7B → Qwen-Image,
     HunyuanVideo; Qwen3-VL 4B → Krea 2, Flux.2; Qwen3-VL 8B → Qwen-Image 2, Flux.2; Qwen3 4B → Z-Image, Flux.2; Qwen3 0.6B →
     Anima; Qwen3-VL 32B → MiniMax H3; Pile-T5-XL → AuraFlow, Pony V7… Filtering by a base model also lists the encoders often
     paired with it, marked "often paired with" (they don't count as that base model's).
   VAEs aren't treated this way: their structure tells the shape of the latent space, not which latent space it is (the SD 3
   and Flux VAEs share a structure but not a latent space), so their base model is still read from metadata and the file name.

**Reading file headers**: through ComfyUI-Custom-Scripts' `/pysssss/view/`, reading only the start with a Range request
(a safetensors header is tens to hundreds of KB; anything over 8 MB is skipped), a few tens of milliseconds per file, a
few at a time. Without it (404), or on a server that ignores Range (answering 200 with the whole file), the first file
is the only one tried and the connection is dropped at once; the library falls back to ComfyUI's `/view_metadata` for
metadata only, so weights can't be recognized until it is installed, after which the next visit fills them in.

**Each file is listed once**: ComfyUI-GGUF registers `unet_gguf` / `clip_gguf` on the same folders as
`diffusion_models` / `text_encoders`, and Impact Pack's `ultralytics` contains `ultralytics_bbox` / `ultralytics_segm`.
Files are matched by their location on disk and kept under the folder registered first (ComfyUI's own come first);
files only an alias folder lists (`.gguf`) stay there.

**Trigger words**: the ones the author wrote into the header (`modelspec.trigger_phrase` / `ss_trigger_words`);
otherwise the most frequent training tags (`ss_tag_frequency`), marked as "not necessarily trigger words".
**Used by**: saved workflows whose node inputs name the file. **Missing for workflows**: models a workflow declares a
download link for (node `properties.models`, or the newer top-level `models`), that a node currently uses, and that
aren't on this server; only `https://huggingface.co/` and `https://civitai.com/` links (ComfyUI's own frontend's
allow-list) and ModelScope's `https://modelscope.cn/` and `https://modelscope.ai/` (1.10.0) count. Civitai's other
domains (`civitai.red`, `civitai.green`) are the same site: pasted links and links in workflows are rewritten to
`civitai.com` before resolving and downloading, and the token only goes to `civitai.com` (1.9.1); ModelScope's `www.`
hosts are rewritten the same way.

What is read file by file (the few metadata fields the base model, trigger words and title need, the family the weights
were recognized as, the type a text encoder was recognized as, a GGUF's architecture) is remembered in the plugin's data
folder by server, folder, name, size and modification time: the first look at a few hundred files takes ten seconds or so,
later ones only list the folders. Families and pairings are worked out again on every listing, so changed rules apply at
once; when the weight table or the text-encoder tables change, the remembered results are dropped and read again.

**Downloading**: paste a link (a HuggingFace file, `/blob/` or `/resolve/`; a Civitai model page, with or without
`modelVersionId`, or download link; a ModelScope model page or file; any other direct link). It is looked up first (file
name, size and a suggested folder: from the model type on Civitai and for models in ModelScope's AIGC section, from a
folder name in a HuggingFace / ModelScope file path, otherwise you pick), then downloaded onto **that ComfyUI**.

**ModelScope** (1.10.0): model pages `/models/{repo}` (and tabs such as Files), folder pages `/tree/{revision}/{folder}`,
file pages `/file/view/{revision}/{path}`, direct links `/resolve/{revision}/{path}`, and the official SDK's download URL
`/api/v1/models/{repo}/repo?FilePath=` are understood. For a model or folder page, a single model file inside
(`.safetensors`, `.ckpt`, `.gguf`, `.pt`, `.pth`, `.bin`) is the one; with several, the candidates are listed and you're
asked to paste that file's address. Models in the AIGC section: type Checkpoint / LoRA / VAE → checkpoints / loras / vae,
the registered base model type (`VisionFoundation`) and base model repository (`BaseModel`) go through the same family
table as above, and the author's trigger words and display name come along; ordinary repositories get no guessed family.
The international site `modelscope.ai` is a separate site (same API, its own models and accounts), asked on its own and
never rewritten to `.cn`. Downloads use the `/resolve/` link (large files redirect to a signed CDN address, which gets no
token).

Downloads take the first route that works:

1. ComfyUI's own download API: 0.38.0 has none;
2. **ComfyUI runs on this computer** (its model folders exist here and the files match what it reports): written
   straight in, first as `name.mosael-part` and then given the real name; with byte progress and cancel (only its own
   partial file is removed), and a free-space check before starting. This comes first even when ComfyUI-Manager is
   installed (1.13.2): the Manager can't show progress or stop, and tokens would have to go into its download URL;
3. **ComfyUI-Manager (V4 or later; the old Manager cloned into custom_nodes isn't supported, 1.15.0)**, for a ComfyUI on
   another machine: that machine downloads it, without byte progress and without
   a way to stop it once started (the Manager can't stop a single task; cancelling only stops Mosael waiting). Its security
   policy only allows this when ComfyUI listens on a local address or `network_mode = personal_cloud` in
   `user/__manager/config.ini`; a LAN ComfyUI started with `--listen 0.0.0.0` refuses by default, so the plugin turns the
   reason in the log into plain words, remembers it and warns in the model library next time;
4. none of these: it says so and gives the step you can take (install the V4 Manager, built into ComfyUI 0.4.0 and later:
   `pip install -r manager_requirements.txt` and start with `--enable-manager`; change `network_mode`; or put the direct
   link into `models/<folder>/` yourself).

**Nothing existing is overwritten**: a name already taken must be changed first (a `name (1).ext` suggestion is
offered), and it is checked again when writing (a hard link gives the file its real name and fails if the name exists).
Model files are never deleted, renamed or moved; no custom nodes are installed and the Manager's settings are not
changed.

**Picking model files in generation forms** (1.9.0): the parameter for a workflow input that picks a checkpoint, LoRA,
VAE, text encoder… says which model folder its files are in (`x-model-folder`, recognised by input name and by node for
shared names: CLIPLoader's `clip_name` is text_encoders, CLIPVisionLoader's is clip_vision). AI Studio, boards and the
workflow node use it to read this connection's model library: each item in the list has a thumbnail (or a per-folder
placeholder), its base model and first trigger words, which can also be searched; after picking a LoRA with trigger
words, a line below lists them and "Add to prompt" appends them to the prompt (skipping ones already there).

**When downloading through ComfyUI-Manager**, the download dialog says up front that a Civitai token, when one is
needed, goes into the download URL and stays in that machine's Manager task history; that HuggingFace and ModelScope
tokens can't be passed at all (the Manager takes no request headers, and neither site has a way to put the token in the
URL), so files that need one fail; that there is no byte progress; and that cancelling after it starts doesn't stop the
download on that machine. Manager V4 doesn't restrict model downloads by site (only by its security policy), so
ModelScope links work through it too. Civitai and ModelScope links are looked up without the token first (public models
need no login) and only retried with it when the site asks for a login (ModelScope answers 404 for private models it
won't show, so a 404 is retried with the token too).

**Credentials**: enter a "HuggingFace token" on the connection for gated or private HuggingFace repositories, a
"Civitai token" for Civitai models that need a login, and a "ModelScope token" for private or restricted ModelScope
models (get one at modelscope.cn/my/myaccesstoken; it is sent both as `Authorization: Bearer` and as the `m_session_id`
session cookie, like the official SDK; the international site has separate accounts and tokens). Each token goes only to
its own site (ModelScope's to modelscope.cn / modelscope.ai; never to the storage a download redirects to) and never
into results or errors; a Civitai download through the Manager can only carry it in the URL, so it stays in that
machine's Manager task history.

### Model info: NSFW, source, finding on Civitai, preview videos (1.13.0)

Decision in the Mosael repository's ADR 0038 §9. The plugin hands over the raw facts; the host combines the verdict,
fetches and caches the media, and confirms before writing anything back.

- **NSFW signals** (`nsfw_signals`, `tools/nsfw.py`): **metadata** — adult tags make up at least a tenth of the training
  images in `ss_tag_frequency` (one or two stray images don't count), plus words in the file name and title (camelCase split);
  **Civitai** — the version matched by hash, or downloaded from Civitai through Mosael, has its model marked `nsfw`. The host
  adds the manual mark and local detection (both on the Mosael side): any signal saying yes counts, and a manual mark beats
  them all.
- **Source** (`source`, `tools/provenance.py`): the page recorded when Mosael downloaded the file (a HuggingFace / ModelScope
  file page, a Civitai version page), otherwise what the file's metadata says, or the Civitai version matched by hash. Kept in
  the persistent directory by server + folder + name + size; a changed file (different size) no longer counts. No link is ever
  guessed from a file name.
- **Find on Civitai** (`{"op": "lookup"}`, `tools/lookup.py`): with ComfyUI-Custom-Scripts installed, that machine computes the
  SHA256 (`GET /pysssss/metadata/<folder>%2F<name>`; the first time it reads the whole file and keeps the result in a `.sha256`
  next to the model) and Civitai is asked `/api/v1/model-versions/by-hash/{SHA256}` — a match is exact to the version. Without
  it, Civitai is searched by file name and only **exactly one** version whose original file name matches exactly and whose size
  is within 1 KB counts (marked `filename`; the user confirms before anything is saved back); several look-alikes count as none.
  A miss is recorded too, so a batch doesn't make that machine hash the file again for a while. A match brings the source page,
  the model's NSFW flag, the base model Civitai lists (refining a family only known as SDXL / Wan / Flux into Illustrious,
  Wan 2.2…, source `civitai`) and a few examples (`remote_previews`: 512-wide images; for versions whose examples are only
  videos, the `transcode=true,width=512` video). Civitai's public API needs no key; requests carry a browser-like User-Agent
  (the default one gets a 403).
- **Save as preview** (`{"op": "save_preview", "folder", "name", "path"}`, `tools/previews.py`): the host puts the picture
  (shrunk to a 512-wide PNG, or the 512-wide mp4) at `path`; the plugin uploads it to temp through `/upload/image`, then
  `POST /pysssss/save/<folder>%2F<name>` with `{"filename", "type": "temp"}` — pysssss copies it next to the model, named after
  the model with the uploaded file's extension (`x.png` / `x.mp4`). That route overwrites a file of the same name, so the host
  only calls it when the server has **no** preview yet. Without ComfyUI-Custom-Scripts, `preview_tools.save` is false and
  `save_note` says what's missing; the buttons are greyed out. Detection: `GET /extensions` lists its `betterCombos.js`
  (save, read by name) and `modelInfo.js` (hashing).
- **Preview files next to the model** (`sidecars`): `.mp4` / `.webm` preview videos named like the model, and for names with
  `[ ]` the image kinds ComfyUI's preview route can't find (it globs, and brackets break the pattern) — listed relative to
  `sidecar_base` (`/pysssss/view/`); the host reads them by exact name after the preview route says there's none. Not listed
  without pysssss.

## Workflow library (1.11.0)

### Official workflow examples

Like ComfyUI's templates, the "Official workflow examples" button lists the official workflows bundled with this plugin
and lets you install only the ones you tick:

```text
minimax_h3_open.json
minimax_h3_continue.json
minimax_h3_talk_open.json
minimax_h3_talk_continue.json
minimax_h3_dialogue_voice.json
minimax_h3_image_t2i.json
krea2_keyframe_two_stage.json
flux3_keyframe_blockout.json
flux3_keyframe_scene_character.json
moss_keyframe_scene_character.json
```

`minimax_h3_dialogue_voice.json` (1.28.0) is for drama dialogue shots: the shot's keyframe is both a reference image and
anchored at frame 0 by `MiniMaxH3AddGuide` (the composition holds), and the character's reference voice goes into
`ref_audios`; the prompt asks the character to speak "in the voice of `<Audio 1>`, with the emotion of this shot". The
reference fixes the voice and H3 performs the delivery from the picture — the same character sounds the same across
shots without a flat dub (ADR 0101, revision 2).

The two "H3 digital human" examples (`minimax_h3_talk_open.json` / `minimax_h3_talk_continue.json`, 1.29.0) drop the
second latent-upscale pass too and render one 12-step pass straight at 1344×768: the second pass's
`MiniMaxH3LatentUpscaleCombined` left a regular grid on smooth areas such as skin and walls. The continuation moves the previous
segment's latent guide (`ApplyLatentGuide`, 39 frames of context) from the second pass into this one, keeps the first pass's
decode-and-scale `AddGuide`, and saves this pass's latent (ADR 0092 revision).

Each entry has a name and a one-line description. It first checks, without writing, which files already exist and which
node types and model files each one needs. Cards are laid out in a grid and each has its own Install button; installing
one card writes only that file under `workflows/mosael/examples/`, never overwriting. Node packs and models are still
installed from each workflow's details — the cards list them, but this action does not install nodes or download models
automatically.

After a plugin upgrade, an installed example whose content differs from the bundled version is marked “Update available”
in the card and the workbench panel. Updating asks for confirmation and then overwrites that one file (local changes to
the same workflow are lost); other installed examples are untouched.

The connection's "Workflow library" on the Plugins page: every workflow saved on this ComfyUI (ADR 0035), in the same
layout as the model library — subfolders on the left, search, kind filter, sorting and three view densities on top. Each
workflow gets a card: a thumbnail of its node graph (drawn from the nodes' positions and links in the workflow, not a
screenshot of ComfyUI; API-format graphs have no positions and are laid out by dependency), the inputs / parameters /
outputs it takes and produces, the model files it uses (present or not), missing node types (and the node pack each
comes from, when the Manager's mapping knows), and missing models whose download URL the workflow declares.

A node type counts as missing when it is not in this ComfyUI's object_info **and** is not a frontend-only node (Note,
Reroute, PrimitiveNode, KJNodes' Set / Get, rgthree's Fast Groups Bypasser / Label / Bookmark and the like never exist on
the backend); subgraph instances don't count either.

**Pre-submit checks only cover the part ComfyUI will execute (1.29.1)**: the output nodes (or the one picked with "run
this node" on the canvas) and everything upstream of them (`graph.executed`). Community workflows often carry half-wired
nodes that reach no output — an encoder left unconnected next to Set / Get nodes, a Get whose output goes nowhere —
which ComfyUI neither validates nor runs; Mosael used to check required inputs on every node and refused the whole
workflow because of them. Required inputs, model files and stale dropdown values are now checked on the executed part
only; **missing node types are still checked across the whole graph**, because ComfyUI rejects a prompt containing any
node type it doesn't know.

Mosael can change the workflow files on that machine directly, always through ComfyUI's own userdata API and **never
overwriting**:

- copy (the copy gets a new graph id — two graphs with the same id would get clashing tool names) and rename / move: if
  the target exists you're told so and offered a free name;
- delete is **not a hard delete** (ComfyUI's DELETE is, so the plugin never calls it): the file moves to
  `.mosael-trash/workflows/<deletion time UTC>/<original path>` in the user directory, outside `workflows/`, so neither
  ComfyUI's sidebar nor the plugin's model list shows it; Mosael's "Trash" can restore it, asking for another name if the
  original place is taken. To really delete it, remove that folder on the machine;
- after every change the host refreshes this connection's models and tools right away.

Folders (1.13.0): the left column is the tree of subfolders in `workflows/` — the same folders as ComfyUI's own workflow
sidebar, nothing kept on the side. The listing also reports `folders` (every subfolder, relative to `workflows/`;
`GET /api/v2/userdata?path=workflows` lists empty ones too, and an older ComfyUI without that endpoint only yields the
folders that hold files). Three ops change them, never overwriting and always checking the machine first:

- `make_folder`: ComfyUI has no "make a folder" call, so the plugin writes a hidden placeholder file, `.mosael-folder`
  (ComfyUI creates the parent folders when writing a file; neither ComfyUI's sidebar nor the plugin lists hidden files).
  An existing name (compared ignoring case, the machine may run Windows) answers with a clash and a free name;
- `rename_folder`: one `move` of the whole folder (`shutil.move` on ComfyUI's side moves folders too), the workflows in it
  get new paths; an existing target answers with a clash and is never merged into; a folder can't move into itself; a
  case-only rename goes through a temporary name (on a case-insensitive disk the target "already exists");
- `trash_folder`: **only empty folders** (no visible file inside; empty subfolders don't count) move into the trash folder —
  ComfyUI can't delete folders and the plugin never hard-deletes; a folder that still holds files answers
  `{"not_empty": true, "count": n}` and nothing is touched. Move the workflows out or delete them one by one first (each
  confirmed, each restorable): taking a whole folder of workflows away at once is too easy to regret, and non-workflow files
  in it (archives) would land in the trash where Trash can't list them.

Moving a workflow to another folder is `rename_workflow` (a missing target folder is created); a workflow that is no longer
there (ComfyUI answers 404) is reported as such rather than as "HTTP 404".

"Open in editor" (1.11.1): the listing also reports this ComfyUI's web address. The Mosael desktop app opens its
interface in this connection's own embedded browser and, once the page is ready, opens that workflow through the ComfyUI
frontend's own workflow list (ComfyUI's URLs only understand templates, shares and graph ids, so they can't open a saved
workflow); the web version opens a new tab and tells you which workflow to open from the "Workflows" sidebar. Save in
ComfyUI, come back to Mosael, and the workflow library plus this connection's models and tools are fetched again. If
ComfyUI sits behind a reverse proxy that needs a login, sign in once in that embedded browser.

## Import and fill in (1.12.0)

"Import" in the workflow library: drop a file in, pick one, or paste JSON or a link.

- **What it understands**: the JSON from ComfyUI's Save / Export and from Export (API); PNG / WebP files saved by ComfyUI
  (the workflow is embedded in the image; the UI format is used when present, otherwise the API format); archives (the
  first workflow inside, the rest listed in a note); links only from HuggingFace, Civitai, ModelScope and this ComfyUI
  itself (the network permissions the plugin declares), and a web page instead of a file is called out.
- **The API format has no layout**: values are put back according to this ComfyUI's node definitions, links are rebuilt
  and nodes are placed left to right by dependency, then it is saved in the UI format, so ComfyUI's sidebar can open it
  and the plugin can read it; the preview says the positions were laid out automatically. Images produced through Mosael
  only carry the API format (the plugin doesn't send the UI workflow when it submits), so importing them works the same way.
- **Preview before saving**: the node graph, the parameters it takes, missing node types with their node packs, and
  missing models; it is saved into `workflows/` without overwriting (a free name is offered on a clash) and gets a new
  graph id (so its tool name doesn't clash with the original).
- **Missing node packs**: with ComfyUI-Manager (V4), after you confirm, they are installed one by one through it (registry
  packs at their latest version, git-only packs from git); ComfyUI must restart to load them, which also goes through
  the Manager (confirmed again; running tasks are interrupted). The Manager's security policy: installing node packs
  needs ComfyUI to listen only locally or `network_mode = personal_cloud`; restarting needs `security_level` no stricter
  than normal. When refused, you're told what to change or how to install by hand.
- **Missing models**: those with a declared download URL download from the model library in one click (same dialog,
  same route).

## Forms are entries of a workflow (1.20.0, ADR 0045)

A workflow with a form used to be replaced by that form: the model picker, the tool and boards showed only the form's
items under the form's name, so you could not tell which workflow it was, and the full set of parameters was out of
reach. Now a workflow has a **full workflow** entry (everything it can take, always there) and one **form** entry per form:

| | Full workflow | Form |
| --- | --- | --- |
| Model id | the path (`krea2-text-2-image.json`, as before) | `<path>#<form id>` (`krea2-text-2-image.json#app`) |
| Tool name | `wf_<id>` (as before) | `wf_<id>_<form id>` (`wf_0ef16828a002_app`) |
| Main name | the file name without `.json` | the form's title ("Form" when it has none; "Untitled form" from 1.21.0) |
| `group` | `{"id": path, "label": file name, "entry": "full"}` | `{…, "entry": "form"}` |

- The name has two layers that are never joined into one string: the main name belongs to the entry, the workflow it
  comes from is in `group` (the host shows "From krea2-text-2-image · connection name" as a second line, and "Full
  workflow · connection name" for the full workflow when it has forms).
- A file holds at most one form in this version, and its form id is always `app` (its key in `extra.mosael`); when a
  workflow can hold several forms, the file is rewritten with this one as `{"id": "app"}`, so stored references stay.
- **A one-off rename** (`moved`): before 1.20 a workflow's path and tool name meant its form when it had one; from this
  version they mean the full workflow. The answers to `op: models` and `op: tools` carry
  `moved: [{"key": "form-entries", "from": old name, "to": the form entry's name}]`, and the host does it once per
  connection, pointing stored references (board cells, workflow nodes, AI Studio sessions, default models, generation
  records…) at the form's entry, so what runs and what you see after the upgrade is what you had.
- `list_workflows` lists one item per workflow describing the full workflow, with its forms under `forms` (form id,
  title, model id, tool). The workflow library's "inputs / parameters" describe the full workflow too; forms are under "Form".

## Several forms per workflow (1.21.0, ADR 0045 step 2)

The same graph often wants several uses ("Quick" exposes just the prompt, "Fine-tune" also exposes size and steps). A workflow can now
have **several forms**, each an entry of its own: model `<path>#<form id>`, tool `wf_<id>_<form id>`, listed right after the full
workflow in model pickers, workflow nodes and boards, in the author's order (`group.order`: the full workflow is 0, forms count from 1).

- **Storage format version 2**: on the graph `extra.mosael = {"version": 2, "forms": [{"id", "title", "description", "graph_items"}, …]}`
  (the order is the listing order, at most 20); on nodes `properties.mosael = {"forms": {<form id>: {<input>: {label, order, main?,
  choices?}}}, "result"?: true}`. "Only this node's images" (`result`) belongs to the workflow, not to a form. Marks pointing at a form
  that isn't there, and forms with duplicate or malformed ids, join no form and are cleared on the next save.
- **Form ids**: the single form of the previous format becomes `app` (the `#app` / `_app` stored since 1.20 stay valid); new ones get 6
  random lowercase letters or digits from the plugin — not the title (it changes) and not a sequence number (delete one, add one, and
  stored references would silently point at another form).
- **Writing**: `annotate` and the workbench's `app_marks` take **all** forms (`forms: [{id?, title, description, items}]`; no id means a
  new form) plus the result marks and rewrite the `mosael` parts as a whole; the workbench reads the canvas again after writing to pick
  up the ids the plugin gave.
- **Files in the previous format**: this version only reads version 2 (no branch on the reading side for old formats). A version-1 file
  is treated as having no forms and reported as `unsupported` (`upgradable: true`); its form entries are absent until upgraded. Cells
  and sessions pointing at `#app` say "the forms are in the old format; upgrade them in the workflow library" when run, not "model not
  found" (the host asks `explain`, see the next section). The catalog also reports how many workflows on the server need upgrading
  (`library_upgrades`); the host sends one notification and shows a banner at the top of the workflow library.
- **`upgrade_marks`**: `{"op": "upgrade_marks", "paths": [{path, modified}]}` reads each file, rewrites it as version 2 and overwrites
  it with the modification time it was read at — the same rules as `annotate`: only the `mosael` parts change, keys keep their place,
  the original layout is kept (not a byte else changes); a file changed on that machine in between is skipped (`stale`), one that isn't
  version 1 is left alone (`skipped`). After the rewrite the form with id `app` keeps reporting the one-off `form-entries` rename, so for
  people coming straight from before 1.20 the host does it once if that connection hasn't yet.
- **The `app` answer** carries each form's model id and tool name (`model`, `tool`; the workbench asking about the canvas passes `path`
  too): the host uses them to count where Mosael uses the form before the author deletes it.
- A form without a title (the one rewritten from the previous format, if it never had one) is named "Untitled form"; the editor requires
  every form to have a title.


## Keyframe examples: character turnaround + scene (1.26.0, replacing the two Krea2 ones of 1.25.0)

A first frame for "Topic to finished video" has to reference the character **and** the location. Each 1.25.0 Krea2 example
missed one: the single-image one used only the turnaround's front view (losing side and back), the two-image one kept the
scene image's framing (a close-up still came out wide), and leaving the scene out lost the set. 1.26.0 hands over the **whole
turnaround and the scene image together**:

- `flux3_keyframe_scene_character.json` "FLUX.3 keyframe · character turnaround + scene": FLUX.3 Image Klein edit
  (`Set Reference Multi Latent`, two references), 16 steps, cfg 1. Measured (5090, lantern shop + Shen Qinghe's turnaround):
  one person, braid, jacket pattern, apron and the shop's props all match; a wide shot from the door kneeling at the altar and
  an over-the-shoulder medium shot follow the text. Models: `flux3-image-klein-int8-convrot`, `qwen3vl_4b_int8_convrot`
  (CLIP type flux3), `flux2-vae`.
- `moss_keyframe_scene_character.json` "MOSS-Image keyframe · character turnaround + scene": MOSS-Image SFT + the edit LoRA
  (`Text Encode MOSS-Image Edit`, edit_format Moss-Image-Edit), 30 steps, cfg 4. One person and the camera follows, but looks
  and set fidelity are below FLUX.3; more permissive licence (Apache 2.0). Models: `moss_image_sft_int8_convrot`,
  `qwen3.5_9b_w4a8_gptq` (CLIP type moss_image), `flux2-vae_small`, `moss_image_edit_lora_rank_64_bf16`. Needs ComfyUI 0.43+.

Both have exactly two reference slots ("character turnaround", "scene"); prompts need no `<ref_image_0>` tokens (measured:
the model still tells the person from the place).

## Keyframe example: blockout camera + character + scene (1.26.1)

With the two above the camera can only follow the text. Every full-video shot already renders a blockout first (ADR 0029),
and the blockout is what decides camera, framing and staging. It used to come third, after the subject and the location, so a
two-slot workflow never received it: keyframes copied the concept art's framing and the blockout, the keyframe and the video
disagreed (spotted by the maintainer on scene 1).

- `flux3_keyframe_blockout.json` "FLUX.3 keyframe · blockout camera + character + scene" (recommended for "Topic to finished
  video"): the same FLUX.3 Klein edit with three slots in order, **blockout camera (required) → reference 1 → reference 2**
  (the last two are `Optional Load Image` and may be empty). The blockout is **always first**, so a shot without a subject
  passes "blockout + location" and nothing changes meaning. Putting it third (subject → location → blockout) was tried:
  without a subject the location and blockout moved up, the prompt's order was wrong, and the model stacked both images into
  one collage (measured on shot 1).
- Measured (5090, scene 1 shots 1 and 3, same seed): the wide street with only blockout + rainy-street art comes out as one
  picture receding into depth; the medium back shot with blockout + grey-robed passer-by + stone-bridge art follows the
  blockout's back view, bridge on the left and staging, with no grey mannequins left.
- Same models as the FLUX.3 example above.

## Keyframe example: Krea2 two-stage (1.29.0, recommended for "Topic to finished video" and "Drama episode")

The FLUX.3 one takes blockout, turnaround and design sheet in one go, and on **wide shots** it sometimes hands the turnaround
and the 2×2 design sheet back as a four-panel collage (measured on shot 16 of a drama's second scene).
`krea2_keyframe_two_stage.json` "Krea2 two-stage keyframe" splits it into two stages, one job each:

- **Stage one · layout**: Qwen-Image 2.1 edit (`TextEncodeQwenImage21`, three reference images, 25 steps, cfg 1) drafts the
  shot from the blockout — camera, staging and set from the blockout, materials and light from the design sheet. The host's
  prompt goes into this box ("Prompt · layout draft").
- **Stage two · character finish**: Krea2 identity edit (`Krea2EditModelPatch`, the draft `aligned` to hold the layout, the
  turnaround beside it as the character reference, 8 steps) repaints the draft with the face, hair and outfit from the
  turnaround. Its instruction is fixed and comes in through `StringConcatenate`, so the plugin doesn't take it for a prompt box.
- **No finish without a character**: the host passes blockout → main character → location and drops missing ones, so only
  when **all three** loaders have an image is the second one a person; with two (no character, or no location) a lazy
  `ComfySwitchNode` returns the draft. Krea2 adds people to empty shots.
- Measured (5090, the same blockout / turnaround / design sheet, same seed): shot 16 comes out as one picture with the boy on
  the back stair; the close-up matches the turnaround; about 19 s for an empty shot, 38 s with a character.
- Models (official file names with download links): `qwen_image_2.1_bf16`, `qwen3vl_8b_int8_convrot`,
  `qwen_image_2.1_vae_bf16` (Comfy-Org/Qwen-Image-2.1); `krea2_turbo_int8_convrot`, `qwen3vl_4b_bf16`, `qwen_image_vae`
  (Comfy-Org/Krea-2); LoRA `krea2_identity_edit_v1_2` (conradlocke/krea2-identity-edit). If your files sit in a subfolder,
  pick them again in the workflow.

## Dynamic combos expand by the chosen option (1.26.0)

Graphs saved by the newer frontend do not mark a `COMFY_DYNAMICCOMBO_V3` (e.g. `Set Reference Multi Latent`'s `resolution`)
as a widget in `node.inputs`. Only marked ones were read, so the input and its sub-inputs went missing and ComfyUI answered
"execute() missing 1 required positional argument" (even for the official template). Dynamic combos are now always widgets,
and their sub-inputs expand from the option chosen in `widgets_values`.

## Fixes (1.21.4)

- **Nodes with the same title get node numbers in parameter names**: copied nodes with one title (two "Detailer CLIP Text Encode
  (Positive Prompt)" in the maintainer's moodyKrea) used to give "title · Text · title" twice, identical; now the node name appears once
  and names that still clash end with the node number ("… · Text #730"), matching the canvas (`labels.numbered`, shared by the fillable
  items and the parameter table). The English ordinal reads `2nd KSampler` instead of `KSampler #2`.
- **`list_workflows` gives no full-workflow `tool` for a workflow with forms**: that tool isn't in the agent's tool list
  (`agent: false`), so the agent used to get a name it couldn't call; run it through `forms[].tool`, or through generation with the full
  workflow's model id for every parameter.

## Fixes (1.21.3)

- **Workflows that only produce text are "text"**: caption / prompt-from-image workflows that save no file used to report `kind`
  `image` from `workflows` / `list_workflows` (the `kind_of` fallback); now they report `text` (`graph.shown_kind`: every output node is
  text). Running and wiring inputs still follow `kind_of`.
- **The catalog fingerprint watches more model folders**: text_encoders, clip, clip_vision, model_patches, style_models, audio_encoders,
  latent_upscale_models (only the ones the server has). A newly installed text encoder shows up in `CLIPLoader`-style dropdowns without
  waiting for some other change.

## Saying what went wrong (1.22.0)

When a generation fails, the plugin now hands over the **shape of the failure** (`failure`, see "Failure shape" in docs/PLUGIN_MANIFEST)
besides the failure text, so the host's AI Studio failure card and board cells say it in plain words and offer the right actions:

- **Did the remote fail, or did we just not get the result** (`remote`): ComfyUI reported an execution error, the task was interrupted,
  that ComfyUI no longer knows the task, or it finished without output files — `failed`: retrieving again would only return the same
  error, so the host shows no "Retrieve again". The task was submitted but ComfyUI became unreachable, or fetching the output files broke
  off — `pending`: ComfyUI may still finish, so the host offers "Retrieve again" (keeps waiting with the receipt, nothing is resubmitted).
  Before, it didn't tell them apart and showed "Retrieve again" even after ComfyUI had reported a KSampler error.
- **One plain sentence** (`summary`): a node execution error reads "ComfyUI hit an error at the “KSampler” step" (the node's title in the
  graph, or its class), and ComfyUI's own words (`detail`, "KSampler: …") go into the card's Details. The cases that were already worded
  (missing model file, no CLIP / VAE in the checkpoint) split their sentence and the fix into `summary` and `hint`.
- **Known causes** (`hint`, `known_failures.py`): when ComfyUI's words contain a known phrase, a sentence on where to fix it comes along.
  It knows `hostbuf_file_reader_read failed` for now — that ComfyUI's comfy-kitchen or comfyui-workflow-templates is too old (needs
  ≥ 0.2.37 / ≥ 0.11.77). Adding one is one more line in `KNOWN`.
- The failure text (`error`) is unchanged: the task center, logs and the agent still read it.

## Fixes (1.22.2)

- **Reaching ComfyUI through a port forward (UU Remote, frp, SSH forwarding) no longer works only half the time.** The plugin
  used urllib, which puts `Connection: close` on every request; some forwarders drop about half of those connections early
  ("Can't reach this ComfyUI", `Remote end closed connection without response`), and a large `/object_info` was sometimes cut off
  half way (`IncompleteRead`), while the same address worked in a browser. Requests now go over `http.client` and keep their
  connection open (one connection per thread within a call, closed at the end), without that header.
- A read request (GET, HEAD) whose connection is dropped, or whose answer stops half way, is retried once on a fresh connection.
  POSTs (queueing a job, writing a file) are never retried — they would run twice.
- Finding ComfyUI on this computer goes through the same connection code.

## Fixes (1.22.1)

- **A known cause is split into "why" and "how to fix"**: `hint` in the failure shape is no longer one sentence but `cause` (one
  sentence) plus `steps` (one sentence per step; a command to type goes in that step's `command`). The host shows the cause and the
  steps separately and sets the command in a monospace block with a copy button — before, `pip install -U comfy-kitchen
  comfyui-workflow-templates` sat in the middle of a long paragraph. The upgrade command now carries the minimum versions
  (`"comfy-kitchen>=0.2.37" "comfyui-workflow-templates>=0.11.77"`). A missing model file and a checkpoint without CLIP / VAE use the
  same shape.
- To add a known error to `known_failures.py`: `Known(pattern, cause, steps)`, with steps as `Step(text, command)`.

## The upgrade gap, and renames in the workflow library (1.23.0, ADR 0045 revision 2)

- **An old-format workflow with forms reports no entries until it's upgraded** (`app_form.Marks.forms_await_upgrade`): `op: models` /
  `op: tools` leave out its full entry, and naming it directly says to upgrade first. Old references (board cells, sessions, workflow
  nodes and scheduled tasks storing `<path>` / `wf_<id>`) meant the form back then; listing it would run the full workflow instead. Left
  out, they fall into the host's "remembered but unavailable · needs upgrade" path. Old-format files with only result marks are listed
  as before. Once upgraded both entries and the one-time move come back.
- **`op: explain` gains a `tools` half**: `{"op": "explain", "tools": ["wf_…"]}` → `{"tools": [{name, label, group, reason, upgrade}]}`
  — why a workflow's plugin node is unusable (old-format forms to upgrade, form deleted, workflow gone, can't run); the `ids` half also
  recognises a full entry id in the gap.
- **Rename answers carry `moved`**: when `rename_workflow` / `rename_folder` succeed they report what each entry's model id became, and
  the tool names that changed (id-based names don't; path-hash names do; the not-yet-upgraded old form counts too) for that workflow or
  every one in the folder. The host moves its stored references in the same request and records nothing in the one-time move ledger.

## Fixes (1.23.1)

- The manifest gains `generation_noun` (`{"zh": "工作流", "en": "workflows"}`): the Plugins page row, the list dialog, its
  search box and the refresh button say “workflows”, not “models” — what it hands over is workflows and their forms.

## Fixes (1.23.4)

- **A 42-tool catalog no longer trips the host's 1 MB line.** The tool list carries a few-hundred-option dropdown for every node input
  that loads a model file (LoRA, checkpoint, VAE, text encoder), and one graph has several nodes sharing the very same table — the
  maintainer's tool list had grown to 1.06 MB, of which 580 KB were the same 77 tables repeated 403 times. The whole response used to
  be refused (`pluginErr_outputTooLarge`, the Plugins page row read “The plugin output exceeds the size limit (1 MB)”), leaving the
  previous tool list in place. Repeated tables now travel once, in the response's `shared_tables`, with every cell pointing at them
  (`x-shared-table`); the host expands them back cell by cell, so the stored `input_schema` — the one workflow nodes, boards and the
  Plugins page's “Try it” form read — is byte for byte what it was, whole dropdown included. Plugins may only do this when the host
  says it accepts it (`accepts` in the request, see docs/PLUGIN_MANIFEST); an older host still receives every table in full and still
  reports the oversize response loudly. The model catalog travels the same way (892 KB → 370 KB on the maintainer's server).

## Fixes (1.23.3)

- Canvas editing now normalises nullable collections in ComfyUI's current workflow format before planning a batch. Connecting an
  unused output whose `outputs[].links` was `null` used to fail during planning with `AttributeError: 'NoneType' object has no
  attribute 'append'`. Root graphs and subgraphs share the same normalisation boundary; the live canvas is still changed only after
  the whole batch is approved.
- Canvas summaries now include node position and size. `set_position` can move multiple root-graph or subgraph nodes in one batch, so
  the Assistant can arrange a workflow from its connections while preserving the single-step undo contract.
- Canvas summaries also include native ComfyUI spatial groups. The Assistant can create, rename, move, resize and remove groups in root
  graphs or subgraphs with `add_group`, `set_group` and `remove_group`; grouping shares the same confirmation and one-step undo as node
  movement, and removing a group leaves its nodes intact.

## Fixes (1.21.1)

- **Form marks that aren't version 2 are refused on write**: `annotate` and the workbench's `app_marks` change nothing when the graph's
  `extra.mosael` is version 1, written by a newer plugin, or has no recognisable version, and say to "Review and upgrade" or update
  Mosael. They used to be read as "no forms": the workbench's Forms tab still offered to write and "Only this node's image" still marked
  results, the bridge rewrote the canvas from the empty set, and one save wiped the author's forms for good. An `extra.mosael` that isn't
  an object at all (hand-broken) is overwritten as before.
- **One unreadable model file is flagged, not fatal**: `/view_metadata` answers 5xx for a zero-byte, unfinished or truncated
  safetensors; the plugin used to pass that on and the whole model library (and the thumbnail model pickers in generation forms) failed.
  Now that file is listed with `broken: true` (shown as "Unreadable file") and the rest as usual; it counts as read, so that machine isn't
  asked again until the file changes (size or modification time), e.g. once the download finishes.

## Why a remembered entry is missing (1.21.2)

A model id saved on a session, a board cell or a workflow node may later be gone from the catalog. The host keeps showing the saved one,
says why and refuses to run it (no default model stands in); it asks the plugin for the reason:
`{"op": "explain", "ids": [...]}` → `{"models": [{"id", "label", "group", "reason", "upgrade"}]}`. Read-only, at most 50 ids per call;
ids that aren't this ComfyUI's and entries that still exist are not returned. The cases are told apart:

- the workflow's forms are still in the previous format: the reason above (Review and upgrade in the workflow library), `upgrade: true`;
- the workflow exists but this form is gone: "The workflow “X” no longer has this form (it was deleted)";
- the workflow is gone: "This ComfyUI no longer has the workflow “X”: it may have been renamed, moved to another folder or deleted";
- the workflow and the entry exist but it doesn't convert or produces no media: the reason found while reading it.

`label` is the entry's main name — by then the form's title usually can't be read, so it says "Form of X" (the previous format's form
isn't read); `group` has the same shape as in the catalog. The catalog no longer carries `unavailable` (the 1.21.0 field); this is the
only place reasons come from.

## Simplified forms (1.13.0; formerly "app forms")

The counterpart of RunningHub's "AI apps" (ADR 0038, first slice): the author picks the few items others should fill in
from **everything a workflow can take**, names and orders them, narrows choices, marks which output node is the result,
and keeps that as a simplified form for the workflow. AI Studio, boards and workflow nodes use this form when they pick
the workflow, and so does the agent when it calls it; a workflow without one still lists everything automatically.

- **Where to edit it**: Workflow library → a workflow's detail → "Simplified form" → "Edit simplified form". On the left, everything the
  workflow can take, grouped by node with its current value and a "+" to add it; in the middle, "Selected items" as cards (drag or
  ↑ ↓ to reorder, rename in place, settings for main prompt and narrowed choices, "Start with a suggested set" while
  empty) and "Results from"; on the right, a live preview drawn with the generation panel's own controls. It works in the
  web build too, without the embedded canvas; the workbench's Simplified form panel shows the same editor as Available / Selected / Preview tabs.
- **What a node is called** (`labels.node_name`, 1.13.0): the title the user gave it in ComfyUI; otherwise ComfyUI's own
  name for that kind of node — the per-language translation from `/i18n` (the locales custom node packs ship), the Chinese
  name of common core nodes (`CORE_NODE_ZH`; ComfyUI's API doesn't serve core nodes' Chinese names), the object_info
  `display_name` — and the class name only when there is nothing else. Reading object_info also fetches `/i18n` once and
  folds it in (`labels.with_i18n`), so fillable items, clash hints, input slots, "Results from" and tool output names all
  use the same name. Fillable items also carry `node_label` (the editor groups by it) and `hint` (ComfyUI's `tooltip` for
  the input, per language). `title` and `node_label` come back as a `{"zh", "en"}` pair — the plugin hands the name over per
  language and never picks one, and **the host picks the sentence for whoever is reading** (the same path as `hint` and
  `schema`'s own `title` / `description`). The thing that does *not* happen: the pair travelling all the way to the front end
  so it could pick for itself and match **every** language in search. That was tried and the maintainer took it out ("building
  a whole compatibility scheme just for a ComfyUI/Mosael language mismatch is unreasonable"), so search compares the one
  picked sentence — a Chinese UI showing `加载图像` will not find a canvas name of `Load Image (as Mask)` unless another field
  carries it (`node_title` does when the user titled the node). Node number and class only appear in the hover detail for
  troubleshooting.
- **What can be filled in** (`graph.items`): the derivation the generation catalog and the tool inputs used to do
  separately is now one. Each item is anchored on `<node id>.<input name>` (the graph-level seed, size and runs have no
  node), the same parameter keys as before, so values saved on boards and workflow nodes don't need migrating. Nodes
  inside a subgraph can't be on an app form yet.
- **How form items enter the catalog**: a text field marked "Main prompt" is Mosael's prompt box (several fields of the
  same role get the same text); other text, models, numbers, dropdowns and switches are entries in the parameter form
  with your names, in your order, all on the first screen; a narrowed dropdown only offers those choices; nodes that load
  inputs are input slots, **each slot named in order** (your name, or the node's name); seed, size and runs use Mosael's
  own controls. The app name replaces the model's name in the model picker.
- **Items you don't pick run as authored**: they are not on the form and are not written — a prompt field not marked as
  the main prompt keeps the text saved in the workflow, an unpicked seed follows the workflow's own setting (fixed stays,
  randomize changes), and stale keys saved on a board cell are no longer written into the graph. The tool
  ("Workflow · name") takes only the form's items as well.
- **The form itself in the catalog** (1.18.0): a workflow with a simplified form also hands Mosael the form —
  its name, description and every item in the form's order with the form's names (`form`, see the plugin manifest docs),
  and a main prompt that may be left empty brings the sentence saved in the workflow (`prompt_default`). AI Studio's
  Engine settings is then that form: its items, in its order, with its names; the main prompt says it is the box below and
  shows the saved sentence that runs when the box is left empty, with one click to put it into the box.
- **Results**: output nodes marked as the result are the default of "Results from" ("Your result (node name)") instead of
  a guess; save nodes can be marked too (two save nodes, keep only the high-resolution one). "Results from" can still be
  changed every time. Every output a generation returns carries the node it came from (`source_node` in the output's
  parameters).
- **Where it is kept**: in the workflow's own JSON — `properties.mosael` on nodes (`expose`: name, order, main prompt,
  narrowed choices; `result`) and `extra.mosael` on the graph (`version`, app name, description, seed / size / runs).
  ComfyUI's frontend saves such extension data back as is, so the form travels with copies, renumbered nodes, exports and
  other ComfyUI servers, and a deleted node takes its marks with it; everyone using the same ComfyUI sees the same form.
- **Writing it back**: the **only place Mosael overwrites an existing workflow** (`annotate`): only the `mosael` marks
  change; other extensions' keys, nodes and links are left exactly as they are. Every save is confirmed first, naming the
  server and the file. It carries the modification time read with the workflow, and if the file changed in between
  (saved in ComfyUI) nothing is written: "it was just changed in ComfyUI, open it again". If the workflow is open in
  ComfyUI with unsaved changes, saving it there will undo this change.
- **Items that no longer match**: every description checks that the node is still in the part of the graph that runs
  (not muted, not bypassed, connected to an output), that the input is still a value to fill in (not turned into a link)
  and that narrowed choices are still in the dropdown. Items that don't match are left off the form, listed in the
  workflow's detail and can be removed in one go.
- **Version** (as of 1.13.0–1.20.0; from 1.21.0 it is version 2, see "Several forms per workflow" above): only `extra.mosael.version` `1` is read. Other versions are treated as having no app form, with a notice;
  when the shape changes later, the plugin will ship an operation that rewrites the workflow files on that machine after
  one confirmation — the reading side doesn't understand old versions. On a graph without `extra.mosael`, marks on nodes
  don't count (they came along with nodes copied from another workflow).

## Workbench (1.13.0)

The second slice of ADR 0038: the Mosael desktop app opens ComfyUI's own canvas full screen in the connection's built-in browser (every
custom node works as usual) and docks Mosael's panels on the right: models, missing items, app, run & results. The canvas is reached
through a hard-coded script the Mosael main process injects (pull-only); on the plugin side there are only a few ops, none of which
touches files on that machine:

- `node_folders`: which model folder each input of the node selected on the canvas (node type + input name) picks from — the same
  table as the generation form's `x-model-folder` (`labels.model_folder`), a lookup only. Each input carries the current values of
  the node's drop-downs; an input that picks a text encoder also gets `encoders` back (1.17.0): which encoders the CLIP loader's
  current type uses (`fits`) and which ones ComfyUI loads the same whatever the type says (`any_type` — Anima's official template,
  for one, pairs stable_diffusion with Qwen3 0.6B). The panel lists the fitting ones first and marks the ones outside the recipe.
- `search_sources`: when the workflow gives no download address for a missing model, search Civitai, HuggingFace and ModelScope by
  its file name (the full name → without the extension → without a precision suffix) and return candidates (site, repository, exact
  file name, size, base model, a link the download accepts); exact names come first and are marked `exact`, similar ones never are.
  A site that fails goes into `failed` and the rest still answer; results are kept for 10 minutes in the plugin's data directory.
  It doesn't touch the ComfyUI server.
- `app` with `content`: reads the graph on the canvas right now (unsaved changes included); the same answer as for a file, without a
  path or modification time.
- `app_marks`: what an app form / result marks change on the canvas (`properties.mosael` on each marked top-level node, `extra.mosael`
  on the graph). It is the same function `annotate` writes files with (`app_form.apply`), so the mark format lives in one place;
  changing the canvas and saving is ComfyUI's own save.
- `generate` with `graph` (`prompt` / `workflow` / `client_id`): runs the graph on the canvas right now, without reading the file or
  filling parameters; missing nodes and models are still checked before submitting; the frontend's `client_id` is used (the canvas
  highlights the running node as usual) and the UI-format graph goes into `extra_pnginfo.workflow` (outputs dragged back into ComfyUI
  keep their layout). It follows the run by polling the history only, **without opening a WebSocket**: ComfyUI keeps one connection
  per `client_id`, and a second one would push the canvas off. Every output of the kind comes back with the node it came from
  (`source_node`); the workbench groups them by node and offers “Only this node's images”. Resuming after a restart still goes by prompt id.

Tested frontend: ComfyUI 0.38.0 / frontend 1.53.10 (read-only checks: injecting the bridge, probing, selection, export, `graphToPrompt`,
the dirty flag, plus the trackpad / mouse setting's key and the two requests it tries to write back to the server; nothing was
queued or saved). If a frontend lacks something the bridge uses, that panel says it isn't supported and the canvas keeps working.

## Local ComfyUI: pick a folder, Mosael starts and stops it (1.14.0)

If you already installed ComfyUI, you no longer need a terminal: when you create the connection (or later on it), set "Where it runs" to "Use my own install"
and enter its folder (ADR 0041).

- **Confirm before anything runs**: "Check and use" asks once (it runs code from that folder on this machine); then the plugin
  checks the folder: the level with `main.py` and `comfy/`; for the Windows portable build either the outer
  `ComfyUI_windows_portable` or the inner `ComfyUI` works. The interpreter is, in order: the one you chose, the portable build's
  `python_embeded\python.exe`, a `venv` / `.venv` in the folder or the one above (`Scripts\python.exe` on Windows). A trial
  `import torch` (30-second cap) reports the ComfyUI version, Python, PyTorch, GPU (MPS / CUDA / CPU only) and its memory,
  the Manager (pip package / none; with only the old Manager in custom_nodes it warns that it isn't supported and gives the
  commands to switch to the pip version, 1.15.0) and pysssss; if torch can't be imported, the folder can't be used.
  Importing torch isn't enough: it also checks which required packages from ComfyUI's requirements.txt are missing
  (installed or not, versions aren't compared); if any are, the folder can't be used either, and the message says which
  environment to run `pip install -r requirements.txt` in.
- **The command**: `python main.py --listen 127.0.0.1 --port <port>`, plus `--enable-manager` only when the Manager's pip package
  (`comfyui_manager`) is installed (the old Manager in custom_nodes is ignored; it still starts), plus `-s` for the portable build like its own launcher; extra arguments from Advanced go at
  the end (the port and listen address may not be set there). None of its files are changed. Mosael picks the port when the
  folder is set up (the first free one from 8189) and writes it into the server address; when you change the port, the plugin
  moves the local data it kept under the old address (model-library cache, tool map).
- **Starts when used, stops when you quit**, and Mosael restarts it if it crashes. When installed node packs need a restart, a
  local server is stopped and started by Mosael rather than through the Manager's restart.
- **Add pysssss**: if it's missing, the connection says what's missing; "Add" (after a confirmation) downloads the pinned commit
  (`609f3af`, checked by sha256) into `custom_nodes/ComfyUI-Custom-Scripts`; it loads on the next start.
- **Found on this computer**: the plugin page probes `/system_stats` on local ports 8188 and 8000 (the official Desktop's
  default) and offers to connect to a ComfyUI it finds, as a regular "Connect to a server" connection.

## Local ComfyUI: let Mosael install it (1.15.0)

If you have never installed ComfyUI, set "Where it runs" to "Let Mosael install it" when you create the connection (or later on it) (ADR 0041 §4):

- **The install plan first**: whether this machine can install it — a Mac with Apple silicon (PyTorch from PyPI comes with MPS)
  or Windows + NVIDIA (it reads the driver version and the GPU's compute capability from `nvidia-smi`: 20 series and newer get the
  CUDA 13.0 build and need driver 580 or newer; 10 series and older get the CUDA 12.6 build and need 560.76 or newer); Intel Macs,
  AMD and CPU only aren't supported in this version, and it says why (Linux servers arrived in 1.16.0, see the next section) — which PyTorch, how much disk space at least (5 GB
  on a Mac, 8 GB on Windows), where it goes, the steps, and where it downloads from. The confirmation names the machine the
  downloaded code runs on.
- **The installation includes** the [ComfyUI 0.50.0](https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.50.0) source (verified by SHA-256), a `.venv` built with the Python that ships
  with Mosael, PyTorch 2.14.1 / torchvision 0.29.1 / torchaudio 2.11.0 (the CUDA build comes from the PyTorch source under Admin
  → Download sources; on a Mac from the pip source), `requirements.txt` and `manager_requirements.txt` (the pip ComfyUI-Manager,
  started with `--enable-manager`), and pysssss (`609f3af`). It goes into `local-services/<connection>/` in Mosael's data folder,
  not the plugin folder, so uninstalling the plugin doesn't take the models with it.
- **While it installs**: the step, the file being downloaded, how much and how fast; you can cancel. Each finished step is recorded
  (`mosael-install.json`), so after a cancel, a dropped network or a shutdown, "Resume" starts from the first unfinished step, and
  packages already downloaded stay in the shared pip cache. Failures are explained in plain words, including which source to
  switch; "Install log" has the full output of every step. Mosael then starts it once and counts it as installed only after a
  healthy start. **No models are downloaded**: pick them in the model library afterwards.
- **When Mosael ships a different Python minor version**: the connection says the environment needs a rebuild; one click rebuilds
  only `.venv` and what's installed in it, leaving the source and models alone.
- **If GitHub is slow**: set a GitHub mirror prefix under Admin → Download sources (put in front of the original address); the
  archives are checked by sha256, so a mirror can't change their content. Downloads use the proxy from Settings.

## More for the local ComfyUI (1.16.0)

ADR 0041, step 3:

- **Shared models folders**: both local ways of running it can also use models folders you already have — another ComfyUI's
  `models` (picking the ComfyUI folder works too), an A1111 / Forge webui folder or its `models`, or a copy kept when uninstalling —
  without copying them. A folder is saved only if it's recognised: ComfyUI subfolders match by name (the old `clip` / `unet` names count
  as `text_encoders` / `diffusion_models`), A1111 / Forge follow the table ComfyUI ships. It goes through ComfyUI's own
  `--extra-model-paths-config`; that file lives in Mosael's data folder (`local-services/<connection>/extra_model_paths.yaml`),
  **never in your ComfyUI folder**. The connection page shows what each folder was recognised as, whether the running ComfyUI loaded
  it and how many models it sees there (a new one takes effect after a restart). **Read-only**: new downloads from the model library go
  into its own `models`; models in shared folders get no preview images written next to them and aren't looked up by hash (that writes
  a `.sha256`), only by file name and size.
- **Stop when idle**: unless it's set to keep running, it stops after a while without use (30 minutes by default, under Advanced;
  0 = never) to free GPU memory, and starts again when it's used. Before stopping it asks its own queue (`/queue`): running or queued
  jobs keep it up, and so does not getting an answer; an open workbench or embedded editor counts as use.
- **Update and go back** (the copy Mosael installed): the connection page's Version row says which version is installed and offers
  “Update to x” when a newer pinned version exists. An update unpacks the new source next to the old one, records the installed packages
  (`pip freeze`) before installing dependencies, switches to the new source (`models`, `custom_nodes`, `user`, `input` and `output` move
  along), installs the new dependencies and starts it once; **if any step fails, or it doesn't start healthily, it goes back to the
  earlier version** (source moved back, changed packages reinstalled from that record). After a successful update the earlier version is
  kept, so “Go back to y” doesn't download anything; the next update replaces it. A change cut short (Mosael closed forcibly) refuses to
  start and says so; “Go back to y” tidies it up. New installs default to 0.50.0. The pinned table also retains 0.47.0 and 0.45.0.
  Resuming an installation preserves the extracted version even after it leaves the table. Updates use the latest upstream
  release and fall back to the pinned table only when upstream cannot be checked.
- **Uninstalling**: deleting a connection or uninstalling the plugin asks whether to delete the copy Mosael installed too, optionally
  keeping the models (moved to `local-services/kept-models/<connection name>` in the data folder, ready to add back as a shared models
  folder). Only that install folder in Mosael's data folder is deleted, without following links out of it; a folder you picked yourself
  is never touched.
- **Linux servers** (x86_64 + NVIDIA): the same table as Windows picks the CUDA build of PyTorch, using the Linux driver minimums
  (580.65.06 for CUDA 13.0, 560.28.03 for CUDA 12.6), and the system needs glibc 2.28 or newer; ARM Linux and machines without an
  NVIDIA GPU (or a container without the GPU passed in) are told why.

## The agent in the workbench: reading and diagnosing (1.17.0)

Step one of ADR 0042. The workbench's right column gains a fifth tab, "Assistant" (on Mosael's side): the agent can read the
workflow on the canvas, find what's wrong with it, find official templates, and look up node types and node packs (changing and
creating are step two, see the next section). On the plugin side there are a few read-only ops (all on the "workflow library" tool,
which the host asks through):

- `canvas_summary`: the UI-format graph (including `definitions.subgraphs`) squeezed into a summary for the agent: every layer (the
  root graph and every subgraph definition) with its nodes, widget values, what is wired to what (`"in": {"model": "4.MODEL"}`)
  and where each subgraph is used; nodes are written as paths from the root (`12`, `12:5` inside a subgraph). The raw graph is not
  handed over.
- `check_graph`: a findings list per node (severity, cause, fix): missing node types (and which pack provides them), missing models
  (found in another subfolder, or the workflow names a download URL), link type mismatches, unconnected required inputs (saying when
  the upstream node is muted / bypassed), values not in a dropdown, missing input files, numbers out of range, width / height not a
  multiple, base model families that don't match a LoRA / ControlNet (as recognised by the model library), and the last run's error
  split onto nodes (`#3 Value 0 smaller than min of 1: steps`, `Model in folder … not found`). V3 input types
  (`COMFY_MATCHTYPE_V3`, `COMFY_AUTOGROW_V3`, `COMFY_DYNAMICCOMBO_V3`) are understood. Only the node types the graph uses are
  fetched, one `/object_info/<class>` each, not the whole catalog.
- `templates`: reads the official template package's `index.mcp.json` (merged with `index.<language>.json` for the interface
  language) and templates shipped by node packs (`/workflow_templates`), searching by task, model and keywords; every result says
  whether this machine has the models it needs (the same file in another subfolder, or another precision of the same model, counts
  as found), the total size and the minimum ComfyUI version. The index is kept in the plugin's data folder per
  `installed_templates_version` and language.
- `template`: fetches one template and adapts what it can to this machine first (the same file in another subfolder, another
  precision of the same model; every change is reported), and asks how big the still-missing files are (HEAD, no download); returns
  the adapted graph and its summary (the host only hands the summary to the agent).
- `node_types`: a node type's inputs (type, required, dropdown options, default, range) and outputs. Named classes are fetched one by
  one; searching by name or description needs the whole `/object_info`, fetched in one place only (`node_catalog.catalog`) and kept
  in the plugin's data folder, refetched when the length reported by `HEAD /object_info` changes (a pack was installed, ComfyUI
  restarted).
- `node_packs`: the node packs installed on this machine (ComfyUI-Manager V4's `/v2/customnode/installed`) and the nodes each provides
  (`getmappings?mode=cache`); given a graph, which pack each of its nodes comes from and who can supply the missing ones.
- `node_pack_search`: by keywords or "these node types are missing": Manager's mappings first, then the official Comfy registry
  (`/nodes/search`).
- `node_pack_info`: a look before installing: the registry status of the newest version (`Flagged`, `Banned`, deprecated) and the
  latest normal version, publisher, license, downloads, stars, last release; whether the dependencies touch torch (depending on
  torch / torchvision / torchaudio / xformers / triton directly is high risk); whether the OS, accelerator (CUDA / MPS) and ComfyUI
  version fit this machine; if installed, which version and what changed after it; which of the graph's missing nodes it provides.
  The registry is reached through the egress proxy the host provides.

The plugin also ships a skill, `skills/comfyui-workflows/SKILL.md` ("ComfyUI workflows"): start from official templates, adapt them to
this machine's models, read the graph before changing it, say how big missing downloads are first, search and download a missing
model only through the confirmation card, install a node pack only after checking the registry and only with a restart, run a saved
workflow (or the saved canvas) through the confirmation card, never save for you, and write nodes as `#12` (the interface turns that
into a clickable "locate"). Skills of plugins that ship with Mosael are on by default.

Tested against: a sandbox ComfyUI 0.39.0 / frontend 1.53.10, the maintainer's 0.39.0 + Manager V4.2.1 (read-only GETs), and the
Comfy registry (the newest rgthree-comfy version is `Flagged` right now).

## The agent in the workbench: changing and creating (1.17.0)

Step two of ADR 0042. The Assistant can change the workflow open on the canvas and open one in a new tab. **Changing the open workflow
always lists the changes first: nothing touches the canvas until you click Apply on the confirmation card, and a single Ctrl+Z undoes
the whole batch; a new tab leaves the open ones alone. Neither is saved** — whether and where to save is up to you, in ComfyUI. On the
plugin side:

- `edit_plan`: the agent's batch of changes is checked op by op against the workflow on the canvas and this ComfyUI's node
  definitions, and applied to a copy. The ops: `add_node` (a temporary name like `$a`, widget values, which node to sit next to),
  `remove_node`, `connect` / `disconnect` (by input and output **names**, not slot numbers; connecting into an input that is already
  wired replaces that link), `set_widget`, `set_title`, `set_position` (absolute canvas coordinates, so a batch can arrange nodes),
  `add_group` / `set_group` / `remove_group` (native spatial groups),
  `bypass` / `mute`; nodes inside a subgraph are written `12:5` — that changes the
  subgraph's **definition**, so every place it is used in the workflow changes; subgraph boundary slots with `add_subgraph_input` /
  `add_subgraph_output` / `remove_subgraph_io`, wired inside as `@in.<name>` / `@out.<name>`; `promote_widget` / `unpromote_widget` (the
  way frontend 1.53 does it: a same-named input on the boundary wired to that widget); `to_subgraph` / `unpack_subgraph` (structure
  only, and only as the last op of a batch). It checks that nodes exist, slot names are right, types match, dropdown values exist,
  numbers are in range, and that a wired input isn't given a value. **If any op fails, the whole batch is refused**, with every reason
  listed (in both languages). Otherwise it returns: the normalised batch (for the canvas bridge), a structured change list (which link
  was replaced, values before and after, how many places a changed subgraph is used), a `check_graph` before and after, and what the
  batch fixes and adds.
- `check_graph` also takes a `baseline` (the findings from before): after a change it says which were fixed and which are new
  (problems of the same kind are counted, not matched by node id — packing and unpacking renumber nodes).

On the host side: a batch that would add **errors** doesn't get a card (the agent is told what to fix); after approval the plan is
recomputed against the canvas as it is now, and if another workflow is open or the change list no longer matches (the canvas changed
before Apply), nothing is changed; only then does the workbench bridge get the batch — it checks every op again in the page, changes
nothing unless all pass, and records a single undo step. A new tab is a temporary workflow the frontend opens by name (the way it opens
templates); the bridge never runs Save.

The `comfyui-workflows` skill follows: read before changing, one batch per change, the user clicks Apply, a batch refused before the
card is fixed according to the reasons and proposed again, subgraph edits change the definition, new workflows start from official
templates (opened in a new tab, saying what is missing and how big first).

Tested against a sandbox ComfyUI 0.39.0 / frontend 1.53.10: one Ctrl+Z undid a seven-op batch; a batch with one bad op left the canvas
untouched; a template opened in a new tab stayed temporary and no file appeared in the workflows folder; adding a node inside a
subgraph, adding an output and wiring it, promoting and unpromoting a widget, removing an input, packing and unpacking all changed the
definition.

## The agent in the workbench: downloading, installing, running (host tools in Mosael 2.4.0)

Step three of ADR 0042. The Assistant can now finish what it starts: search for a missing model and download it, install a missing
custom node pack and restart ComfyUI, and run a workflow — including the one on the canvas. These are host tools
(`backend/app/domain/workbench/agent.py`, registered next to the other `comfy_*` tools); the plugin's own lower-level operations
(`model_library` search/resolve/download, `install_nodes`, `run_canvas`) are unchanged.

- `comfy_model_search` and `comfy_model_resolve` are **read-only**. Search takes `filename` (plus `folder`, and `hash` / `hash_type`
  when known) and returns candidates with `filename`, `url`, `size`, `confidence`, `direct` and `sha256`; resolve takes a `url` and
  returns `filename`, `size`, `folder`, `source`, `exists` and `uses_token`. Only the hash-confirmed tier (`direct: true`) may be
  downloaded without the user picking a candidate; `exact` and `likely` are shown to the user, never picked for them.
- `comfy_model_download` takes `url`, `folder`, `filename` and optional `sha256`, shows a confirmation card (site, size, which
  machine, which folder) and returns a `model_download` **job**, not a file. The agent polls `get_job`; when the job finishes the
  connection's model catalog is refreshed, so the canvas dropdowns and `comfy_check` see the file. An existing file is never
  overwritten.
- `comfy_node_pack_install` takes `pack_id` and an optional `version`; the host re-reads `comfy_node_pack_info` before opening the
  card and only proceeds for a **registry** pack with a normal, active version — git URLs, `Flagged` / `Banned` packs and packs whose
  only versions are deprecated are refused with the reason. The card states the publisher, version, dependency risk (torch-touching
  packs are called out) and that **ComfyUI has to restart**. After approval it starts the `node_install` job, **waits for a terminal
  state**, then reboots that ComfyUI (the host restarts a locally managed service, otherwise Manager's `/reboot`); the node-pack
  catalog is read again, and the reboot itself refreshes the host's catalogs.
- `comfy_canvas_run` runs **the saved workflow on the canvas** (including unsaved changes) through the workbench's ordinary Run path
  (`runControls` before → `export` → `run_canvas` → `runControls` after), behind a confirmation card. A workflow that has never been
  saved has no path and is refused — saving stays the user's job in ComfyUI. It returns `job_id`, `generation_id`, `workflow` and
  `kind`; `prompt_id` is not part of that answer and comes from `get_job`. A failure is handed back with `job_id` so `comfy_check` can
  split the error onto nodes. Saved workflows elsewhere still run through their own workflow tool or `run_capability`.
- Downloads, installs and runs are **never silently retried**. Each needs its card, and a refusal or failure is reported with its
  reason instead of being re-sent or worked around.

The `comfyui-workflows` skill follows this loop: missing model → search/resolve → confirm → poll → check again; missing pack →
search/info → refuse unsafe ones → confirm → poll → restart → check again; then run, and if it fails, diagnose with the job id.
`instance_id` is optional on every `comfy_*` tool when exactly one healthy connection exists.

## Progress, cancelling, restarts

- Progress comes from ComfyUI's WebSocket: which node is running (by its name in the interface), the sampler step and
  the node count; if the socket can't connect it falls back to polling. Newer ComfyUI's `progress_state` is understood
  too.
- When a generation task or a streaming tool is cancelled, the plugin tells ComfyUI to stop **this one** task (interrupt
  if it is running, remove it from the queue if it is waiting); other people's tasks on the same machine are left alone.
- When Mosael restarts, a generation that was running is waited on again (by task id) rather than submitted again.
- Before submitting, the plugin checks object_info for the nodes and model files the graph needs and lists everything
  missing at once, queueing nothing. When only some outputs fail validation, ComfyUI still queues the prompt and runs the
  rest; the plugin removes it and says why instead of returning a leftover preview as the result (1.6.1).

## Code

`tools/` uses only the Python standard library:

- `convert.py`: saved workflow (UI graph) → the API graph `/prompt` accepts, following the semantics of the ComfyUI
  frontend's graphToPrompt: widget values ordered by the node definition (graphs saved by older frontends work too),
  muted nodes disconnected, bypassed nodes passed through, frontend-only nodes like Reroute / PrimitiveNode / Get·Set
  removed, and subgraphs expanded into "outer id:inner id";
- `graph.py`: finds prompts / seeds / sizes / slots / output nodes, gathers them into one list of what can be filled in
  (`items`) and a form (`Form`), describes the graph as a model, fills the graph in and collects outputs;
- `app_form.py`: app forms: reads, checks and writes the `mosael` marks in a workflow;
- `workbench.py`: what the workbench asks the plugin: which model folder a selected node's input picks from, and the marks an app
  form changes on the canvas;
- `canvas.py` / `diagnose.py` / `templates.py` / `node_types.py` / `node_packs.py` / `node_catalog.py`: the agent in the workbench
  (1.17.0): the graph summary and how nodes are written, the findings list, official templates (search, adapt to this machine),
  node types, node packs (installed, search, analysis before installing), node definitions (per class; the whole catalog fetched
  in one place and cached by fingerprint);
- `canvas_edit.py`: the plan for changing the canvas (1.17.0): checks a batch op by op, applies it to a copy, the batch for the bridge,
  the change list, the check before and after;
- `labels.py`: plain names for tunable inputs, their order, whether they are common, and the few that aren't tuned in
  Mosael;
- `models.py`: which models exist, which graph is behind a model id, and the list's fingerprint;
- `run.py`: uploading assets, submitting, following progress, cancelling and fetching results (shared by generation and
  the workflow tools);
- `layouts.py`: where an installed ComfyUI sits (`Layout`, `find_layout`) and the two shapes' names — shared by
  `service.py` and `shared_models.py`, so it lives below both;
- `service.py`: the local service: recognising a folder (portable build, venv, trial torch import), the launch command,
  adding pysssss, finding a local server, moving data when the port changes;
- `managed.py` / `versions.py` / `pinned.py`: letting Mosael install it: the plan, installing (or resuming), saying where the
  models are before uninstalling; changing versions (update, go back, tidying up after an interruption); the pinned archives
  (download, sha256 check, unpacking without escaping the folder);
- `shared_models.py`: shared models folders: recognising ComfyUI / A1111 / Forge layouts, writing `extra_model_paths.yaml`,
  counting what each folder contributes;
- `workflows.py`: `list_workflows` / `import_outputs`, and the part that returns outputs;
- `tooling.py`: one tool per workflow: derives inputs and outputs from the graph and runs the current graph;
- `tool_registry.py`: what a tool is called (`tool_names`, `path_name`, `output_key`) and whether a graph can run —
  the read-only face of the registry, used by `tooling.py` and `workflows.py`;
- `server.py`: `server_status` / `list_models` / `interrupt` / `clear_queue` / `free_memory`;
- `library.py` / `families.py` / `weights.py` / `model_files.py`: the model library (model files, file headers with
  metadata and tensor tables, base-model families from metadata, weights and file names, which workflows use a file
  and which models they miss);
- `sources.py` / `install.py`: resolving HuggingFace / Civitai / ModelScope / direct links and downloading in the
  same machine → Manager → explain order;
- `civitai_urls.py`: Civitai's address shapes (the version id inside a download / API / model-page link, the version's
  page URL) — pure parsing, no network;
- `civitai.py` / `lookup.py` / `nsfw.py` / `provenance.py` / `previews.py`: model info: Civitai's API and answer shapes,
  finding by hash or file name, NSFW signals, source, preview files next to the model and saving a preview back;
- `json_style.py`: writing a workflow back in its own formatting (`annotate` changes only the `mosael` marks, every
  other byte stays the same);
- `comfy_http.py` / `ws.py`: talking to ComfyUI.

For the protocol, see `docs/PLUGIN_MANIFEST.md` in the Mosael repository: the sections on doing generation for the host,
streaming tools, and returning several results at once.

While running a task, dropped connections are retried after a short wait (a submit first asks whether it arrived, so nothing is queued twice); listings and health checks do not wait.
