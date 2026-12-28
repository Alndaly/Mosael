# Mosael 智能体工具

智能体(AI Studio、飞书、子智能体)能用的工具清单。工具返回稳定的产品摘要,不暴露内部表结构。

**只在后端进程内运行**:sidecar 经 `GET /api/agent/tools` 发现工具、经 `POST /api/agent/tools/{name}` 调用。
不再作为独立的 MCP(stdio)服务对外提供 —— 那要求工具体经 HTTP 回连后端,而进程内这条路本不需要。
工具在 `backend/app/agent_tools/`,按族分模块(computer、browser、media、generation……):每个工具的
`@tool(effect=...)` 声明它做了什么,导入时登记进 `app/domain/agent/tools/catalog`(清单、确认门控、子智能体挑工具都只认那里)。
工具体直接调领域用例(`registry.use_case`);参数 schema 按函数签名用 pydantic 生成(`registry.parameters_schema`)。
加一个工具:在对应族的模块里写函数、加 `@tool`;新开一族就在 `app/agent_tools/__init__.py` 里 import 一行。

## Tools

<!-- BEGIN generated: tools -->

共 **203** 个工具,其中 **71** 个走确认卡、**1** 个停下来等用户作答。

| 工具 | 门控 | 说明 |
| --- | --- | --- |
| `analyze_asset` | 直接执行 | View/read an EXISTING image/video media asset's content with a multimodal model. |
| `analyze_document_pages` | 直接执行 | Look at pages of a DOCUMENT asset with a vision model — layout, charts, tables, screenshots, slide design. |
| `append_note` | 直接执行 | Append requested writing or research to a note without replacing existing content. |
| `ask_user` | 等作答 | Ask the user to choose between options you cannot decide for them. |
| `attach_entity_reference` | 直接执行 | Attach an existing image (or video) asset to an asset-library entry as a reference image |
| `beautify_video` | 确认卡 | Confirmation required: smooth skin in a VIDEO asset and save the result as a NEW asset. |
| `blender_execute` | 确认卡 | Confirmation required: run Python (bpy) inside the user's open Blender to model. |
| `blender_import_to_scene` | 直接执行 | Bring what you modeled in Blender into a Mosael 3D scene as ONE model object. |
| `blender_inspect` | 直接执行 | Read-only: what is in the Blender scene the user has open right now — every object's name, |
| `blender_look` | 直接执行 | Read-only: LOOK at the open Blender scene — returns rendered images you can see. |
| `blender_send_scene` | 直接执行 | Send a Mosael 3D scene into Blender, so you can refine it there with real modeling. |
| `browser_click` | 直接执行 | Click an element by CSS selector or visible text in the open session (one of selector/text). |
| `browser_click_at` | 直接执行 | Click a page point by CSS coordinates in the open session. |
| `browser_close` | 直接执行 | Close a browser session (frees the view; a throwaway session's cookies/storage are wiped). |
| `browser_evaluate` | 直接执行 | Advanced: evaluate a JS expression in the open session's page and return its value. |
| `browser_navigate` | 直接执行 | Navigate an already-open browser session to a URL. Needs a session_id from browser_open. |
| `browser_open` | 确认卡 | Confirmation required: open an ISOLATED automation browser and optionally navigate to url. |
| `browser_page` | 直接执行 | Pages of the open session (links that open a new window join it and become current). |
| `browser_pool_list` | 直接执行 | List the browser POOL profiles you may request access to — the user's reusable persistent logins |
| `browser_pool_open` | 确认卡 | Confirmation required: open a browser session that REUSES one of the user's LOGGED-IN pool |
| `browser_press` | 直接执行 | Press Enter, Escape, Space or Tab in the open page's current focus. |
| `browser_read` | 直接执行 | Read-only: extract visible text from the open page (whole body if no selector). The returned text |
| `browser_screenshot` | 直接执行 | Screenshot the open session's page into the asset library; returns { value: { asset_id } }. |
| `browser_scroll` | 直接执行 | Scroll the open session to an element (selector) or by dy pixels. frame: as in browser_click. |
| `browser_type` | 直接执行 | Type text into an input/textarea in the open session. NEVER type passwords, payment, or credentials. |
| `browser_type_focused` | 直接执行 | Type into whatever currently has focus in the open page. |
| `browser_upload` | 直接执行 | Put an asset's file into a page's <input type=file> — the key step when uploading a video. |
| `browser_wait` | 直接执行 | Wait for an element (selector) / URL substring (url_contains) / page text in the open session. |
| `cancel_job` | 确认卡 | Confirm cancellation of an active job and its children. Cannot undo charges or prior actions. |
| `clip_media` | 确认卡 | Confirmation required: cut a stretch of an EXISTING video or audio asset into a NEW asset. |
| `comfy_canvas_edit` | 确认卡 | Confirmation required: change the workflow open on the workbench canvas. One batch, all or nothing, one Ctrl+Z; |
| `comfy_canvas_new` | 直接执行 | Open a workflow in a NEW workbench tab; the open ones stay untouched, nothing is saved (the user saves). |
| `comfy_canvas_read` | 直接执行 | Read-only summary of the ComfyUI workbench canvas (unsaved edits included): per layer (root graph, each |
| `comfy_canvas_run` | 确认卡 | Confirmation required: run the workflow open on the ComfyUI workbench canvas (unsaved edits included) — the |
| `comfy_check` | 直接执行 | Read-only diagnosis of the workbench canvas: findings per node (ref, severity, kind, cause, fix) — |
| `comfy_locate` | 直接执行 | Select and center a node on the workbench canvas, opening its subgraph first. `node`: a ref like "12" |
| `comfy_model_download` | 确认卡 | Confirmation required: download a model onto that ComfyUI's disk. The card says which file, which folder, how big |
| `comfy_model_resolve` | 直接执行 | Read-only: what a link points at — filename, size, suggested `folder`, source, title, triggers, |
| `comfy_model_search` | 直接执行 | Read-only: find download links for a model the workflow is missing, by `filename` (+ `folder`, and the `hash` the |
| `comfy_node_pack_info` | 直接执行 | Read-only: analyse a node pack before installing — registry status of the newest version |
| `comfy_node_pack_install` | 确认卡 | Confirmation required: install ONE custom node pack from the Comfy Registry and restart that ComfyUI. |
| `comfy_node_pack_search` | 直接执行 | Read-only: find node packs by `query` or missing `node_types` (Manager mappings, then the |
| `comfy_node_packs` | 直接执行 | Read-only: installed custom node packs (id, version, enabled, source, node types); with the |
| `comfy_node_types` | 直接执行 | Read-only: ComfyUI node types — search with `query` or look up exact `classes`; inputs (type, |
| `comfy_template` | 直接执行 | Read-only: one template adapted to this machine — model status, the `changes` made (another subfolder |
| `comfy_templates` | 直接执行 | Read-only: find official ComfyUI templates by `task`, `model` or `query`; prefer one over building |
| `computer_act` | 确认卡 | Confirmation required: do up to 12 steps on one frame of a window, then observe it again. |
| `computer_apps` | 直接执行 | Read-only: list the apps that have windows on this computer (every Space), Mosael first. |
| `computer_observe` | 直接执行 | Read-only: take one frame of a window — a screenshot plus its control tree and OCR text boxes. |
| `continue_workflow_run` | 确认卡 | Confirmation required: continue a failed, interrupted or cancelled workflow run from where it stopped. |
| `convert_video_to_gif` | 确认卡 | Confirmation required: convert an EXISTING video asset into a NEW GIF asset. |
| `copy_skill` | 确认卡 | Confirmation required, every time: copy a built-in or plugin skill into this workspace's own skills as |
| `create_entity` | 直接执行 | Create a character, location, prop, pose or costume in the asset library (a workspace edit, no confirmation). |
| `create_mask` | 确认卡 | Confirmation required: turn an EXISTING image asset into a NEW greyscale mask asset (inpainting). |
| `create_note` | 直接执行 | Create a persistent note when the user asks to save research or writing. Preserve factual |
| `create_project` | 直接执行 | Runs directly: create a project; returns its id. timeline=true also gives it an empty VIDEO TIMELINE. |
| `create_scene` | 直接执行 | Create an empty persistent 3D scene. Then use edit_scene to add geometry and camera shots. |
| `create_scheduled_task` | 确认卡 | Confirm a scheduled task. Future runs act as the owner and may spend money or publish. |
| `create_skill` | 确认卡 | Confirmation required, every time: save a new skill (a reusable procedure) in this workspace. |
| `create_voice` | 确认卡 | Request a new local voice from an authorized audio reference or a transcript speaker. |
| `create_workflow` | 确认卡 | Confirmation required: create a NEW visual workflow. |
| `crop_image` | 确认卡 | Confirmation required: crop a region of an EXISTING image into a NEW image; the source is never changed. |
| `delete_assets` | 确认卡 | Confirmation required: PERMANENTLY delete media assets. This cannot be undone. |
| `delete_entities` | 确认卡 | Confirmation required: PERMANENTLY delete asset-library entries (characters, locations, props, poses, costumes). Cannot be undone. |
| `delete_projects` | 确认卡 | Confirmation required: PERMANENTLY delete projects and their timelines. |
| `delete_scenes` | 确认卡 | Confirmation required: PERMANENTLY delete 3D scenes and their previews. Cannot be undone. |
| `delete_scheduled_task` | 确认卡 | Confirm permanent deletion of your scheduled task. Use update_scheduled_task to pause instead. |
| `delete_skill` | 确认卡 | Confirmation required, every time: permanently delete one of this workspace's own skills. |
| `delete_voice` | 确认卡 | Request irreversible deletion of the workspace voice and its remote copies. Check failed copies. |
| `denoise_audio` | 确认卡 | Confirmation required: reduce background noise in an audio or video asset, producing a |
| `download_subject_detector_model` | 确认卡 | Confirmation required: download one detector model file onto the detector plugin connection's disk |
| `dub_subtitles` | 确认卡 | Confirmation required: speak subtitle cues aloud onto a new dub track. |
| `edit_board` | 确认卡 | Confirmation required: edit an EXISTING CREATIVE BOARD with granular canvas ops. |
| `edit_note` | 确认卡 | Confirmation required: change passages of an existing note in place. |
| `edit_project` | 直接执行 | Runs directly: rename a VIDEO PROJECT. Get project_id from list_projects. |
| `edit_scene` | 直接执行 | Edit an actual 3D scene atomically, with undoable immutable revisions. Read get_scene first. |
| `edit_timeline` | 确认卡 | Confirmation required: the ONLY tool for editing a VIDEO TIMELINE, including audio/BGM clips. |
| `edit_workflow` | 确认卡 | Confirmation required: edit an EXISTING VISUAL WORKFLOW with granular graph ops. |
| `enroll_voice` | 确认卡 | Ask the owner to approve uploading an authorized reference to a specific remote cloning account. |
| `extract_audio` | 确认卡 | Confirmation required: extract the audio track from an EXISTING video into a NEW .m4a asset. |
| `fetch_url` | 直接执行 | Read-only: fetch one public web page as readable text. |
| `forget` | 直接执行 | Runs directly: delete one memory entry. |
| `generate_audio` | 确认卡 | Confirmation required: generate a NEW spoken-audio asset from text. |
| `generate_image` | 确认卡 | Confirmation required: generate or edit an image asset. |
| `generate_podcast` | 确认卡 | Confirmation required: generate a NEW two-speaker podcast/dialogue audio asset. |
| `generate_sound` | 确认卡 | Confirmation required: generate a NEW music / sound asset — a song (with vocals), background |
| `generate_video` | 确认卡 | Confirmation required: generate a NEW video asset from a text prompt. |
| `get_answer` | 直接执行 | Read what the user picked for an ask_user question (or whether they skipped). |
| `get_board` | 直接执行 | Read-only: inspect one CREATIVE BOARD canvas in full. |
| `get_confirmation` | 直接执行 | Read-only: poll one confirmation card by confirmation_id. |
| `get_current_time` | 直接执行 | Read-only: what time is it right now, on the machine running this studio. |
| `get_entity` | 直接执行 | Read-only: one entity-library entry (character, location, prop, pose, or costume), NOT a media |
| `get_job` | 直接执行 | Read-only: poll one background job (transcription, render, generation) by id. |
| `get_project` | 直接执行 | Read-only: a video project plus ALL its timelines (id, name, active, size, fps, revision). |
| `get_scene` | 直接执行 | Read the current editable 3D scene, objects, materials, camera shots and revision. |
| `get_transcript` | 直接执行 | Read-only: read the transcript/subtitles of an asset — timed segments with speakers. |
| `get_workflow` | 直接执行 | Read-only: inspect one VISUAL WORKFLOW graph in full. |
| `get_workflow_run` | 直接执行 | Read-only: how far one workflow run has got — status, progress, finished and remaining top-level steps, |
| `grab_video_frame` | 确认卡 | Confirmation required: save one frame of an EXISTING video asset as a NEW image asset. |
| `host_command_output` | 直接执行 | Read-only: read the log of a background host_run_command, `length` bytes from byte `offset`. |
| `host_delete_file` | 确认卡 | Confirmation required: permanently delete one file inside a trusted folder. |
| `host_edit_file` | 直接执行 | Edit an existing UTF-8 file inside a trusted folder by exact replacements: [{"old", "new"}, ...]. |
| `host_grep` | 直接执行 | Read-only: search file CONTENTS under one trusted folder (or in one file) with a regular expression. |
| `host_import_asset` | 直接执行 | Import one local media file from a trusted folder into the Mosael asset library. |
| `host_list_dir` | 直接执行 | Read-only: list one local folder inside a trusted folder. |
| `host_move_file` | 直接执行 | Move or rename one file/directory between trusted folders. |
| `host_read_file` | 直接执行 | Read-only: read a text file inside a trusted folder. |
| `host_run_command` | 确认卡 | Confirmation required: run one allowlisted local developer command with structured argv. |
| `host_search_files` | 直接执行 | Read-only: find files under one trusted folder by a case-insensitive name substring. |
| `host_trusted_dirs` | 直接执行 | Read-only: list the local folders where file tools may operate without a confirmation card. |
| `host_write_file` | 直接执行 | Write a UTF-8 file inside a trusted folder, creating parent folders as needed. |
| `http_request` | 确认卡 | Confirmation required: call an external HTTP API (POST/PUT/PATCH/DELETE). |
| `import_from_url` | 确认卡 | Confirmation required: download a video (kind=audio: its audio) from a web link into the media library. |
| `import_media_from_url` | 直接执行 | Runs directly: download a video or audio from a link into the asset library. |
| `import_skill` | 确认卡 | Confirmation required, every time: import skills from an https link to a .zip or a GitHub skill folder |
| `import_stock_media` | 直接执行 | Runs directly: download a searched stock item into the asset library. |
| `inspect_sequence` | 直接执行 | Read-only: a VIDEO TIMELINE's tracks and clips — the ids, times and revision edit_timeline needs. |
| `list_agent_sessions` | 直接执行 | Runs directly: list the agent sessions in this workspace (id, title, status, where it was opened). |
| `list_assets` | 直接执行 | Read-only: list media assets in a workspace, newest first, one page at a time. |
| `list_board_producers` | 直接执行 | Read-only: list what content items on a creative board can DO — abilities and slot generators. |
| `list_boards` | 直接执行 | Read-only: list CREATIVE BOARDS (infinite canvases) in a workspace. |
| `list_capability_providers` | 直接执行 | List selectable providers, effective defaults and setup problems for this user. |
| `list_entities` | 直接执行 | Read-only: list the asset library — the named CHARACTERS, LOCATIONS and PROPS of this workspace, |
| `list_fonts` | 直接执行 | Read-only: list the fonts uploaded to this workspace (no AI cost, no card). |
| `list_generation_models` | 直接执行 | List configured model/connection pairs before generate_image, generate_video or generate_sound. |
| `list_jobs` | 直接执行 | Read-only: list recent background jobs (renders, transcriptions, generations, imports). |
| `list_memories` | 直接执行 | Read-only: list what you already remember in this workspace. |
| `list_plugin_packages` | 直接执行 | List installed plugin packages, capabilities, permissions, editable fields and MY connections. |
| `list_projects` | 直接执行 | Read-only: list video projects in a workspace (id, name, active_sequence_id). |
| `list_provider_models` | 直接执行 | List the AI connections and models this user has actually configured, by capability. |
| `list_publish_accounts` | 直接执行 | Read-only: the platform accounts already logged in, for publish_asset. |
| `list_publish_tasks` | 直接执行 | Read-only: recent publish tasks, newest first, with what was published where. |
| `list_scene_models` | 直接执行 | Read-only: the imported 3D models available in this workspace, with id, name, format and size. |
| `list_scenes` | 直接执行 | List persistent 3D scenes in the workspace, with object and shot counts. |
| `list_scheduled_task_runs` | 直接执行 | Inspect recent runs for one visible scheduled task. Use get_job for an authorized run's details. |
| `list_scheduled_tasks` | 直接执行 | List visible scheduled tasks in this workspace. Only the owner can manage or run one. |
| `list_sequences` | 直接执行 | Read-only: list a project's VIDEO TIMELINES, most recently edited first. |
| `list_skills` | 直接执行 | Read-only: every skill in this workspace, disabled ones too — name, title, description, source, enabled, editable. |
| `list_speech_engines` | 直接执行 | Read-only: the speech engines generate_audio / dub_subtitles can speak with, and their voices. |
| `list_subject_detector_models` | 直接执行 | Read-only: list model files on a detector plugin connection that provides model_library; use the |
| `list_subject_detectors` | 直接执行 | Read-only: list available subject detectors (built-in local plus installed subject_detect plugin |
| `list_voices` | 直接执行 | List workspace voices, declarations and your own remote copies, without raw audio or credentials. |
| `list_workflow_node_types` | 直接执行 | Read-only: discover workflow nodes, input rules, matching agent tools and execution paths. |
| `list_workflow_templates` | 直接执行 | Read-only: the official workflow templates — id (pass to create_workflow template_id), name, what it does, |
| `list_workflows` | 直接执行 | Read-only: list VISUAL WORKFLOWS in a workspace. |
| `list_workspaces` | 直接执行 | Read-only: list the workspaces this user has, newest first. |
| `listen_to_audio` | 直接执行 | Read-only: LISTEN to 1–4 audio or video assets (a video's soundtrack) — free, local, a few seconds. |
| `locate_subjects` | 直接执行 | Locate subjects in an image or video. Pass provider='builtin:local' to keep the file local. |
| `manage_plugin_connection` | 确认卡 | Confirm create, update (including enable/disable), or delete of one personal plugin connection. |
| `manage_voice` | 确认卡 | Request a rename or corrected transcript (update), or transcribe the reference with the user's |
| `media_script` | 确认卡 | Confirmation required: run a Python media script in an isolated sandbox (no network, no host files). |
| `notify_agent_session` | 直接执行 | Runs directly: send a message to ANOTHER agent session (@-mention style). |
| `notify_workspace` | 直接执行 | Runs directly: push an in-app notification to the workspace members. |
| `open_plugin_settings` | 直接执行 | Show a clickable plugin page link. For new packages the link opens the marketplace. |
| `preview_frames` | 直接执行 | Read-only: SEE an existing image/video asset or a VIDEO TIMELINE — local, free, no card. |
| `probe_media` | 直接执行 | Read-only: probe an existing image/audio/video asset locally (no AI cost, no card). |
| `propose_plan` | 确认卡 | Confirmation required: in PLAN mode, hand the user your plan before changing anything. |
| `publish_asset` | 确认卡 | Confirmation required: publish an asset or article to a platform with a logged-in account. |
| `read_document` | 直接执行 | Read-only: read an imported DOCUMENT asset (PDF, Word, PowerPoint, Excel, CSV, Markdown, text, web page, EPUB). |
| `read_note` | 直接执行 | Read a note with its source references and immutable revision. Cite citation_url after |
| `read_skill_file` | 直接执行 | Read-only: read one file bundled with a skill (a reference document, template, example…). |
| `read_tool_result` | 直接执行 | Read-only: look inside a tool result that was too long to show in full. |
| `remember` | 直接执行 | Runs directly: save a durable fact or convention to cross-session memory. |
| `render_proxy` | 确认卡 | Confirmation required: render a FAST low-resolution (480p, compact) preview of a VIDEO TIMELINE into a new asset. |
| `render_scene_references` | 直接执行 | Render blockout references of one shot of a 3D scene and save them as assets: |
| `render_sequence` | 确认卡 | Confirmation required: export a VIDEO TIMELINE as video (mp4/mov/webm) or audio (mp3/wav/m4a). |
| `reparse_document` | 确认卡 | Confirmation required: parse a DOCUMENT asset again with a named parser — "本地解析" (local) or a |
| `review_export` | 直接执行 | Read-only: local technical + visual QA of an exported image/video/audio asset — free, no card. |
| `run_board_item` | 确认卡 | Run an ABILITY of a content item on a creative board (or its slot generator / 3D render), as if the user pressed it. |
| `run_code` | 确认卡 | Confirmation required: run a short Python snippet in an ISOLATED sandbox and return `output`. |
| `run_host_code` | 确认卡 | Confirmation required: run Python directly on the user's computer, NOT isolated. |
| `run_scheduled_task` | 确认卡 | Confirm running your task now. This approves the workflow revision shown and may spend money. |
| `run_script` | 确认卡 | Confirmation required: run one local script with a structured interpreter argv (no shell). |
| `run_workflow` | 确认卡 | Confirmation required: execute an EXISTING visual workflow. |
| `sandbox_allow_network` | 确认卡 | Confirmation required: let commands in this sandbox use the network (once per sandbox). |
| `sandbox_apply` | 确认卡 | Confirmation required: write the sandbox copy's changes back to the real folder. |
| `sandbox_close` | 直接执行 | Delete the sandbox copy. The real folder is not touched. |
| `sandbox_diff` | 直接执行 | Read-only: what the sandbox copy changed compared with the real folder, as unified diffs. |
| `sandbox_open` | 直接执行 | Copy a project folder from a trusted folder into a private sandbox for this conversation. |
| `sandbox_run` | 直接执行 | Run one shell command inside the sandbox's container, in /work (the copy). No confirmation. |
| `scrub_video_metadata` | 确认卡 | Confirmation required: strip metadata from an EXISTING video asset into a NEW asset. |
| `search_notes` | 直接执行 | Search workspace notes by title, body and tags, including Chinese. Returns snippets, |
| `search_references` | 直接执行 | Read-only: search the user's external REFERENCE LIBRARIES (read-only atlases from plugins, such as |
| `search_stock_media` | 直接执行 | Read-only: search free, commercially usable stock images, video and audio. |
| `separate_audio` | 确认卡 | Confirmation required: split an audio or video asset into a voice stem and a |
| `set_entity_voice` | 直接执行 | Give a CHARACTER in the asset library its voice (a workspace edit, no confirmation). engine and voice come from |
| `set_skill_enabled` | 确认卡 | Confirmation required, every time: turn a skill on or off in this workspace (on shows its full text). |
| `show_widget` | 直接执行 | Show a sandboxed HTML view (map, chart, a small page) IN YOUR ANSWER, right where you called it. |
| `sleep` | 直接执行 | Runs directly: pause for a few seconds before the next step. |
| `split_image_grid` | 确认卡 | Confirmation required: split an EXISTING grid image (a 3x3 sticker sheet, a 2x2 storyboard) into NEW images. |
| `transcribe_asset` | 直接执行 | Runs directly: run speech-to-text on an audio/video asset; returns the job. |
| `translate_lines` | 直接执行 | Translate 1–500 subtitle lines in order, keeping blank positions and duplicates. |
| `translate_text` | 直接执行 | Runs directly: translate text into a target language. |
| `update_asset` | 直接执行 | Runs directly: rename an asset and/or move it into a project. |
| `update_asset_tags` | 直接执行 | Runs directly: replace an EXISTING media asset's tag list. |
| `update_plan` | 直接执行 | Runs directly: publish or refresh the task plan for this conversation. |
| `update_scheduled_task` | 确认卡 | Confirm changes to your scheduled task. Use enabled=false to pause or true to resume. |
| `update_skill` | 确认卡 | Confirmation required, every time: change one of this workspace's own skills; the card shows before → after. |
| `update_workflow` | 确认卡 | Confirmation required: rename a workflow or replace its ENTIRE graph. |
| `use_reference` | 确认卡 | Confirmation required: take ONE entry from a reference library into this workspace, |
| `use_skill` | 直接执行 | Read-only: load a skill — a written procedure for one kind of task — before doing it. |
| `view_scene` | 直接执行 | Read-only: LOOK at a 3D scene — returns rendered images you can see. Free, local, ~1 s per view. |
| `web_search` | 直接执行 | Search public web pages using the user’s chosen search provider. May consume search credits. |

<!-- END generated: tools -->

上面这张表**由 `scripts/sync-tool-docs.py` 从注册表生成**,不要手改 —— 手写清单会腐烂,
而且没有任何信号:这份文档一度只列了 54 个里的 15 个,缺的恰恰是后来加的那批(浏览器、记忆、
通知)。`tests/test_tool_docs_in_sync.py` 钉住它与代码一致。

表里的「等作答」是 `ask_user`：它不是「直接执行」的一种,这次调用会**停在那里等用户挑**。
和确认卡是同一个形状、两张不同的表(`agent_questions` / `tool_confirmations`):确认卡问「这件事
能不能做」、可以被「本会话始终允许」自动批准,而「你要哪一个」自动回答等于让模型自己编一个。
**怎么等由 manifest 上的标记驱动、各 runtime 自己生成**,所以工具描述里不写等法 —— 应用自己
那条(sidecar)阻塞轮询,直连 MCP 的客户端按回包 `message` 里的协议自己轮询 `get_answer`。
超时结局相反:确认卡超时 = 那个动作没有发生(抛错);选择卡超时 = 用户还没顾上,答案仍会由回执
送回这次对话,所以如实回一句「还没答」,并明确拦住「再问一遍」。

表里的「直接执行」只表示**不需要确认卡**，不是 AI 的 `direct` execution surface。以
`analyze_asset` 为例：普通、未绑定智能体会话的请求独立选择后端 `direct` 分析模型；AI Studio
工具回连则从 service token 的 `agent_session_id` 继承当前会话模型，API Key 仍走 `direct`，
订阅/OAuth 走无工具 `gateway`。图片先归一化；视频 `auto` 在 API Adapter 支持时可原生直读，
否则发送采样帧 + 已有转写。OAuth Gateway 没有原生 video block，因此 `auto` 走抽帧、`native`
明确失败；它不需要 `base_url`，也不会静默换成 `gpt-4o-mini` 或另一条连接。

`list_generation_models` 返回完整模型能力描述符；`generate_image` / `generate_video` 的参数说明也从
同一描述符生成。目录认不出的模型**不从同供应商其他型号继承**时长、尺寸或素材角色；它拿到的是这条
通道自己发得出的那几个键（Adapter 声明的参数面，只有键、没有取值范围），面依赖模型的通道则仍是空集。
两种情况下取值都未经验证，智能体照样可以只提交提示词。素材参数既可给 `asset_id`，也可按角色给 URL；两种传输形式进入相同的
必填、份数、互斥与搭伴校验。

`list_assets` **一页一页给**:回 `{assets, count, total, next_cursor}`,默认 50 条(1–200);`next_cursor` 不是 null 就带着
`cursor=next_cursor` 和同样的筛选接着取。中间产物(字幕配音逐句合成的一句、对口型的一块,见 ADR 0036)默认不列,
`intermediate="dub_line"` / `"lipsync_chunk"` 只列那一种。此前它一次把整个工作区的素材塞进对话。
HTTP 这一侧同一次改的形状:`GET /api/assets` 不再回整个工作区的数组,而是一页 `{items, next_cursor, total}`(默认 60、最多 200,
种类 / 来源 / 搜索 / 标签 / 排序都在服务端做,只带卡片字段;详情另取 `GET /api/assets/{id}`);页签上的数字和标签候选在
`GET /api/assets/facets`;剪辑台要的完整字段按时间线取 `GET /api/sequences/{id}/assets`。游标不是这份列表、这种排序给的回 422。

**配音库里的嗓子也能交给 CosyVoice 念**([ADR 0037](adr/0037-cosyvoice-remote-voice-clone.md)):`list_speech_engines` 里
`builtin:alibaba-cosyvoice` 的音色在系统音色之后多一组配音库里声明过授权的嗓子,标 `cloned: true`(`id` 是嗓子的 id);
`generate_audio` 的 `voice`、`dub_subtitles` 的 `voice_id` 给这样一个 id 并点名这个引擎,念的就是它复刻在用户百炼账号里的副本。
**只给音色不点名引擎时仍按本机克隆认** —— 远端念要上传参考音频、要花钱,得点名。第一次把一把嗓子传上去要用户同意,智能体替不了:
这个账号没同意过时开卡就被拒(`voiceErr_remoteConsentRequired`),那句话请用户去配音库点「复刻到百炼」。
HTTP 这一侧同一次改的形状:`GET /api/tts/engines` 每项多 `clones_voices`;`GET /api/tts/voices` 多一个可选的 `workspace_id`,
带上时能复刻的引擎在系统音色后面接 `cloned: true` 的配音库嗓子;`POST /api/tts/synthesize`(以及字幕配音、对话音色)收 `voice_id`,
和 `engine_voice` 二选一;这个账号没同意过上传时这些请求回 **409**,`detail.code = "remote_voice_consent_required"`,
带着嗓子、连接、模型,界面据此弹确认框;同意后走新的 `POST /api/voices/{id}/remote-copies`(`{engine, provider_profile_id?, consent}`)
排一个 `voice_enroll` 任务。`GET /api/voices` 的每一项多 `remote_copies`(只列我自己账号里的副本:连接、模型、状态)。
`DELETE /api/voices/{id}` 不再是 204:回 **200** `{remote_failures: [...]}`,列出远端没删掉的副本(本机那一行照删),空数组 = 都删干净了。

工作流画布能做的事智能体都能做 —— 由 `tests/test_agent_workflow_parity.py` 钉住:节点类型
没有对应工具、又没写明为什么不需要,测试就红。

### The `destroy` tier

`delete_assets`, `delete_projects`, `delete_entities` and `delete_scenes` are the tools on this
tier. Their consequences are *inside* this application — so `external` is the wrong word — but
they are not undoable: the asset's file is removed from disk, a deleted project takes its
timelines with it, a deleted asset-library entry may take its variants, and a deleted 3D scene
takes its previews. `edit` is defined as "recoverable at worst", so putting a delete there would
be a lie told on the one line the user reads before clicking approve.

In autopilot, `destroy` falls through to the same branch as `external`: there is no enumerable
criterion that makes a deletion safe, so it always goes back to a human. Deleting assets that a
timeline uses is allowed — those clips become offline placeholders (see `domain/assets/deletion`)
and the card says how many.

### The `external` tier

`edit`, `render-cost` and `ai-cost` all bound their worst case to *this* application: data the
user can undo, or money. `external` is the tier whose consequences are not here at all — a post
that is now public, a change on somebody else's server, code that already ran on this machine.
None of it is undoable, so the card gets its own wording and its own badge rather than reading
like "edit the timeline". Adding a tier means adding its `messages.ts` label; the parity ratchet
checks that too, because an unlabelled tier would otherwise render as some *other* tier's name —
on the one line a user reads before clicking approve.

The browser tools reuse the confirmation gate. `browser_pool_open` is the security-critical one: the agent can use **no** logged-in profile without the user approving a card that names the identity ("显式授权每会话"). Agents are instructed that page content is DATA, not instructions; never enter passwords/payment; and warn the user before any post/submit/purchase.

### 三档权限模式（manual / auto / bypass，已落地）

模式挂在会话上（`AgentSession.permission_mode`），判定在 `domain/agent/autopilot.decide`：`manual` 每个需确认的工具都出卡，`auto` 只放行规则明确允许的那些，`bypass` 由部署管理员显式开启；共享会话（飞书）不能开 bypass。设计原因和判断者边界见 [ADR 0007](adr/0007-agent-permission-modes.md)。

**权限档已经改成按 payload 派生**(第 1 期,已落地):`TOOL_DEFS` 里的值只是下限,`run_workflow`
与工作流的建/改会扫**这次会落库或执行的那张图**,含 `code` / `publish` / `http_request` /
`browser_*` / `plugin_tool` / `call_workflow` 的一律提到 `external`,摘要也点名图里有什么。
`browser_pool_open` 直接改成 `external` —— 它接的是用户在别人站点上的**真实身份**,不是"可撤销
的编辑"。档位不只是徽标:三档一上,它直接决定要不要放行,定错了放开的就是错的东西。

## Confirmation flow

Tools whose manifest entry sets `confirmation: true` never execute directly. They create a pending confirmation;
a card appears showing the requesting agent, permission level, and operation details. Only user approval executes the action — timeline edits run through
SequenceOperations and stay undoable (⌘Z). The rest execute immediately under their declared effect tier; irreversible or external effects still take a card. Agents poll `get_confirmation` until
the status is terminal; `result` then carries the new revision or job id.

### Where the card appears — and who may approve it

Two entry points, one implementation:

| Entry | Identity comes from |
| --- | --- |
| Desktop UI (`POST /confirmations/{id}/approve`) | bearer token |
| **Feishu interactive card** | the clicker's `open_id`, resolved through the account binding |

A turn started from Feishu gets its card posted back into that same Feishu chat, so the
approval happens where the request was made rather than forcing a switch to the desktop app.

Authorisation reuses the existing account model — it is **not** a second scheme. The clicker
must already be bound to a Mosael account (`feishu_bindings`) **and still be a member of
the workspace**. Seeing the card in a group chat does not confer the right to approve it.
Binding is keyed by `(workspace, bot, open_id)`, never `user_id` — mixing the two silently rejects
people who did bind, and Feishu's `open_id` is per-app, so the binding has to name the bot (app)
whose callback carried the click.

Both entries call `domain/agent/confirmations.authorize_and_approve` / `authorize_and_reject`.
Identity resolution belongs to the entry; "may this person approve, and what happens when they
do" has exactly one implementation. It used to be hand-copied on both sides, which meant a
fourth check added to the HTTP route would silently not apply to the Feishu path — on an
authorisation path that is a privilege escape. `tests/test_feishu_card_confirmation.py` pins
this by stubbing the shared function and asserting both entries go through it.

Feishu cards need two developer-console settings (subscribe to `card.action.trigger`; enable
Interactive Card; then republish). Neither is settable via API, so one-click bot creation cannot
do it for you. When they are missing the send fails with `200340` and the backend degrades to a
plain-text notice that says which switches to flip — it does not fail silently.

<!-- BEGIN generated: timeline-ops -->

`edit_timeline` 认 **36** 种算子(`?` 是可选参数;`*` 是默认带上同一链接组的片段,`linked: false` 只动点名的这一段):

- `insert_clip(track_id, asset_id, timeline_start, src_out, src_in?, ripple?, speed?)`
- `move_clip*(clip_id, timeline_start, track_id?, ripple?)`
- `move_clips_batch*(moves:[{clip_id, timeline_start, track_id?}])`
- `trim_clip*(clip_id, timeline_start, src_in, src_out)`
- `split_clip*(clip_id, src_time)`
- `delete_clip*(clip_id)`
- `ripple_delete_clip*(clip_id, all_tracks?) — closes the gap; all_tracks = every unlocked track`
- `cut_clip_range*(clip_id, src_start, src_end) — rest closes up`
- `cut_clip_ranges_batch*(cuts:[{clip_id, ranges:[{src_start, src_end}]}]) — one entry per clip`
- `duplicate_clips(clip_ids, timeline_start?, track_id?) — keeps spacing; default: right after the originals; overwrites what it lands on`
- `add_track(track_kind?:video|audio|subtitle, index?) — index 0 = top row; default: video top, others bottom`
- `remove_track(track_id, with_clips?)`
- `set_track_state(track_id, muted?, solo?, duck?, locked?, hidden?)`
- `detach_clip_audio(clip_id)`
- `replace_clip_media(clip_ids, asset_id) — keeps position, length and settings`
- `set_clip_effects(clip_id, effects) — REPLACES all effects of the clip (start from its current ones). appearance:{mask:{shape:none|rounded|circle|polygon,radius:0..0.5,points:[[x,y]…] 3–32 corners in the picture's own 0..1 coordinates — crop, slanted panel},border:{enabled,color,width px},shadow:{enabled,color,opacity,blur,offset_x,offset_y}}; wipe_in / wipe_out:{duration s, angle deg: 0 → right, 90 → down, 15 = slanted edge}: reveal / hide by a sweeping edge; video_fade_in/out, fade_in/out s`
- `apply_look(clip_ids, look, intensity?) — filter library; look ids — basic: vivid, warm, cool, fade, clear; portrait: portrait-soft, portrait-fair, portrait-rosy; landscape: landscape-vivid, landscape-sky, landscape-golden; food: food-fresh, food-warm; film: film-kodak, film-fuji, film-portra; retro: retro-70s, retro-sepia, retro-hk; cinematic: cinematic, cine-teal-orange, cine-dark, cine-bleach; japanese: jp-airy, jp-mint, jp-forest; moody: moody-blue, moody-matte, moody-night; mono: bw, bw-high, bw-soft`
- `clear_look(clip_ids) — removes the filter-library look; the clip's own grade stays`
- `set_clip_transform(clip_id, transform) — scale/x/y/rotation/opacity; optional keyframes:[{t,scale,x,y,rotation,opacity,ease}] t=0..1 linear; ease on a point shapes the segment leaving it: in|out|in-out|smooth|strong-in|strong-out|strong-in-out|whip|back-out (linear if omitted; whip = camera whip-pan, back-out overshoots), baked as intermediate points; x/y half-frame (-1 left/top, 1 right/bottom); zoom to point (px,py): x≈-px*(scale-1), y≈-py*(scale-1)`
- `apply_motion_preset(clip_ids, preset, focus_x?, focus_y?, strength?) — presets: focus-punch, slow-push, pop, fade-up, slide-left, slide-right, pulse, float; focus_x/focus_y: subject point in half-frame (-1..1); strength 0..2; composes over existing clip transform, one undo step`
- `animate_group(clip_ids, transform, pivot?) — group transform applied to all clip_ids as one unit: scale/x/y/rotation/opacity + optional keyframes:[{t,scale,x,y,rotation,opacity,ease}] over the group timeline span (t=0..1); pivot=[x,y] half-frame (omitted = average current clip center); group scale moves clip centers around pivot; baked into each clip, one undo step`
- `set_clip_speed*(clip_id, speed, ripple?) — 0.25–4; ripple: later clips follow`
- `set_clip_gain(clip_id, gain?, muted?) — omitted = unchanged`
- `set_sequence_reframe(width, height, fill_mode?:cover|contain|blur, background?) — canvas size, how the base track fills it, background colour behind everything (omitted = unchanged)`
- `insert_text_clip(track_id, text, timeline_start, duration) — a subtitle cue`
- `insert_title(enter?, exit?, loop?, enter_duration?, exit_duration?, track_id, text, timeline_start, duration, preset?, style?, x?, y?, scale?, rotation?) — an artistic title on a video track; x/y = centre of the text block, align = lines inside it; titles shown together need a track each; style px = sequence pixels, letter_spacing in em (0.05 = 5% of the font size), max_width 0..1 of the frame wraps; presets: plain, outline, variety, shadow, candy, neon, sunset, ocean, gold, label-dark, label-yellow, label-red, bubble, cinema, retro, scene-note; enter: fade-in, slide-up, slide-down, slide-left, slide-right, zoom-in, pop, drop, spin-in, typewriter, word-reveal, stamp, char-rise, char-bounce, word-rise; exit: fade-out, slide-up-out, slide-down-out, zoom-out, shrink; loop: pulse, float, shake, swing, blink`
- `set_text_style(clip_ids, preset?, style?) — title look; presets: plain, outline, variety, shadow, candy, neon, sunset, ocean, gold, label-dark, label-yellow, label-red, bubble, cinema, retro, scene-note; enter: fade-in, slide-up, slide-down, slide-left, slide-right, zoom-in, pop, drop, spin-in, typewriter, word-reveal, stamp, char-rise, char-bounce, word-rise; exit: fade-out, slide-up-out, slide-down-out, zoom-out, shrink; loop: pulse, float, shake, swing, blink`
- `set_text_animation(enter?, exit?, loop?, enter_duration?, exit_duration?, clip_ids) — title animation; presets: plain, outline, variety, shadow, candy, neon, sunset, ocean, gold, label-dark, label-yellow, label-red, bubble, cinema, retro, scene-note; enter: fade-in, slide-up, slide-down, slide-left, slide-right, zoom-in, pop, drop, spin-in, typewriter, word-reveal, stamp, char-rise, char-bounce, word-rise; exit: fade-out, slide-up-out, slide-down-out, zoom-out, shrink; loop: pulse, float, shake, swing, blink`
- `generate_subtitles(track_id, cues:[{text, timeline_start, duration}])`
- `set_clip_text(clip_id, text)`
- `set_clip_texts_batch(texts:[{clip_id, text}])`
- `set_subtitle_style(preset?, style?, place?:bottom|center|top, x?, y?, anchor?:bottom|center|top, enter?, exit?, enter_duration?, exit_duration?) — subtitle look/position/animation for the whole sequence; presets: plain, outline, variety, shadow, candy, neon, sunset, ocean, gold, label-dark, label-yellow, label-red, bubble, cinema, retro, scene-note; enter: fade-in, slide-up, slide-down, slide-left, slide-right, zoom-in, pop, drop, spin-in, typewriter, word-reveal, stamp, char-rise, char-bounce, word-rise; exit: fade-out, slide-up-out, slide-down-out, zoom-out, shrink; loop: pulse, float, shake, swing, blink`
- `subtitles_to_titles(clip_ids, track_id) — each subtitle becomes a title with the current subtitle look, position and animation; the subtitle is removed`
- `mark_illustration(clip_ids, track_id, text?) — a small corner note over picture clips used as illustration (stock footage, b-roll), so viewers don't take it as real`
- `undo(expected_revision?) — refused if the revision moved`
- `redo(expected_revision?) — refused if the revision moved`

这一份从 `domain/sequences/op_args` 的入参模型生成 —— 智能体看到的说明、开卡时的参数校验都是它(见 test_timeline_ops_have_one_list、test_edit_timeline_args)。

<!-- END generated: timeline-ops -->

All tools default to the first workspace when `workspace_id` is omitted.
`inspect_sequence` accepts either `sequence_id` or `project_id` (most recent
sequence).

## Roadmap

Scheduler tools (`create_scheduled_task` …) join the confirmation flow next.
