# MASTER PROMPT — TUFU AI REEL STUDIO COMPLETE UI/UX REDESIGN

## 1. Your Role

Act as a senior UI/UX designer, frontend architect, full-stack engineer, AI application engineer, video production specialist and QA automation engineer.

Your mission is to completely redesign and improve my existing TUFU AI Reel Studio application into a professional, production-ready, local-first AI video production platform.

Use the attached UI/UX reference images as visual guidance.

Do not simply create mockups. Implement the actual working application inside my existing repository.

## 2. Project Rules

- Project name: TUFU AI Reel Studio.
- Inspect the entire existing repository before making changes.
- Read AGENTS.md, CLAUDE.md, README.md and existing architecture documentation.
- Preserve existing backend APIs, database records, AI integrations and business logic.
- Reuse existing working features.
- Do not create duplicate modules or unnecessary services.
- Do not replace the existing frontend framework without a verified technical reason.
- Do not introduce paid APIs, paid subscriptions or trial-only AI services.
- Maintain local deployment on Windows 11 and Docker Desktop.
- Support English and Khmer.
- Do not reintroduce Thai language.
- Do not fake AI generation, progress, analytics or successful publishing.
- Do not remove working functionality.
- Do not expose credentials or API tokens.

## 3. Mandatory Design System

Create a reusable centralized design system.

Color palette:

- App background: #0B0F19
- Sidebar: #111827
- Card background: #1E293B
- Primary: #7C3AED
- Secondary: #2563EB
- Border: #334155
- Primary text: #F8FAFC
- Secondary text: #94A3B8
- Success: #16A34A
- Warning: #D97706
- Error: #DC2626

STRICT DESIGN RULES:

- NO gradient colors.
- NO linear-gradient.
- NO radial-gradient.
- NO gradient buttons.
- NO gradient backgrounds.
- NO gradient text.
- NO neon glow effects.
- NO excessive glassmorphism.
- NO unnecessary heavy animations.
- Use solid colors only for application UI elements.
- Preserve natural colors in video previews, posters and media thumbnails.
- Use consistent spacing, typography, icons and component sizes.
- Use Lucide icons or the existing icon library.
- Use Inter for English.
- Use Kantumruy Pro or Noto Sans Khmer for Khmer.
- Support dark mode and light mode.
- Ensure readable text contrast.
- Use reusable CSS variables or theme tokens.
- Store user theme and language preferences.

## 4. Application Layout

Build a consistent application shell containing:

### Left Sidebar

Collapsible navigation grouped into:

WORKSPACE

- Dashboard
- Projects
- Media Library

AI PRODUCTION

- AI Reel Generator
- AI Movie Studio
- Long Video to Reels
- AI Video Translator

AI CREATIVE TOOLS

- AI Script Writer
- AI Poster Generator
- AI Voice Studio
- AI Video Editor
- AI Sound Director
- AI Social Media Assistant

AUTOMATION

- Master AI Agent
- Production Autopilot
- Approval Center
- Auto Publisher
- Content Calendar

SYSTEM

- AI Model Manager
- Accounts and Channels
- Job Queue
- System Monitor
- Settings

Include active menu states, tooltips, notification counts and collapsed navigation.

### Top Navigation

- Global search.
- Breadcrumb navigation.
- New Project button.
- Notification center.
- Background job indicator.
- English/Khmer language switch.
- Theme switch.
- User profile.
- Local server connection status.

## 5. Dashboard

Build a professional dashboard showing real data:

- Total projects.
- Videos generated.
- Reels published.
- Pending approvals.
- Active jobs.
- Social media analytics when available.
- Recent projects with thumbnails.
- Quick creation tools.
- Production activity.
- Publishing schedule.
- Master AI Agent status.
- CPU, RAM, GPU, VRAM and disk usage.

Quick actions:

- Generate Reel.
- Generate Movie.
- Import Video.
- Paste Video Link.
- Translate Video.
- Clone Voice.
- Generate Poster.
- Start Autopilot.

Provide meaningful empty states when no data exists.

## 6. AI Reel Generator

Create a professional reel creation workspace.

Input methods:

- Text prompt.
- Script.
- Uploaded video.
- Video URL.
- Image-to-video.
- Long video conversion.

Generation settings:

- Video duration.
- Video resolution.
- Aspect ratio: 9:16, 16:9, 1:1 and 4:5.
- Cinematic, realistic, documentary and storytelling styles.
- Source and target languages.
- AI voice.
- Subtitle style.
- Background music.
- Available AI generation model.
- Hardware performance profile.

Workspace layout:

- Left: input and generation settings.
- Center: video preview.
- Right: editing and AI tools.
- Bottom: production timeline and job progress.

Support preview, generate, cancel, retry and regenerate when supported by the backend.

## 7. AI Movie Studio

Implement a cinematic movie production workflow.

Idea → Research → Story → Script → Characters → Storyboard → Scenes → Video → Voice → Sound → Editing → Quality Check → Export.

Include:

- AI story writer.
- Character manager.
- Character consistency settings.
- Scene editor.
- Shot planning.
- Camera movement settings.
- Scene duration.
- Cinematic style.
- Dialogue editor.
- Voice assignment.
- Storyboard preview.
- Scene-by-scene generation.
- Regenerate individual scenes.
- Poster generation.
- Trailer generation.
- Final movie preview.

Clearly distinguish actual AI video generation from image slideshow generation.

Do not claim realistic video generation is available if the installed model cannot perform it.

## 8. Long Video to Reels

Support uploaded videos and authorized video URLs.

Include:

- Source video preview.
- Automatic transcription.
- Source language detection.
- AI highlight detection.
- Candidate clips.
- Clip relevance scores.
- Start and end timestamps.
- Automatic vertical reframing.
- Subtitle generation.
- Batch reel creation.
- Individual clip editing.
- Export selected clips.

Support long videos of 30 minutes or more through chunked processing when resources permit.

## 9. AI Video Translator

Include:

- Upload or select source video.
- Automatic language detection.
- Source language selector.
- Target language selector.
- Khmer and English support.
- Existing supported languages, excluding Thai.
- Original transcript editor.
- Translated transcript editor.
- Side-by-side comparison.
- Subtitle-only mode.
- Dubbing-only mode.
- Subtitle and dubbing mode.
- Preserve original background audio.
- Voice selection.
- Audio synchronization.
- SRT and VTT export.
- Final translated video export.

Show actual translation and dubbing progress.

## 10. AI Voice Studio

Integrate existing VoxCPM2, Edge TTS and other installed voice engines.

Include:

- Text-to-speech.
- Authorized voice cloning.
- Voice sample upload.
- Background noise removal.
- Voice isolation.
- Voice preview.
- Voice library.
- Emotion and speaking style controls where supported.
- Speed, pitch and volume settings where supported.
- Khmer and English narration.
- Audio waveform.
- WAV and MP3 export.

Require consent for cloning another person's voice.

Show model availability and supported languages accurately.

## 11. AI Video Editor

Create a professional timeline-based video editor.

Include:

- Video preview player.
- Play, pause and seek.
- Multi-track timeline.
- Video tracks.
- Voice tracks.
- Music tracks.
- Sound effect tracks.
- Subtitle tracks.
- Trim, split and delete.
- Crop, resize and rotate.
- Speed adjustment.
- Audio volume adjustment.
- Subtitle styling.
- Undo and redo.
- Auto-save.
- Export settings.

Use proxy previews and lazy loading to reduce memory usage.

Connect all controls to actual supported editing operations.

## 12. AI Sound Director

Integrate the existing AI Sound Director.

Include:

- Voice acting.
- Background music.
- Sound effects.
- Environmental ambience.
- Audio mixing.
- Audio ducking.
- Waveform visualization.
- Track mute and solo.
- Volume controls.
- Audio quality checks.
- Noise reduction.
- Audio synchronization.
- Preview and export.

Use a multi-track mixer interface.

Disable unsupported lip-sync features with an explanation instead of simulating success.

## 13. AI Social Media Assistant

Include:

- AI-generated titles.
- Descriptions.
- Captions.
- Hashtags.
- Content hooks.
- Thumbnail and poster generation.
- Platform-specific content optimization.
- Facebook, TikTok and YouTube previews.
- Content calendar.
- Copy and regenerate actions.

Allow users to edit all generated content before publishing.

## 14. Approval Center

Integrate the existing Telegram approval workflow.

Include:

- Pending approval list.
- Video preview.
- Project details.
- Approve.
- Reject with reason.
- Improve.
- Regenerate.
- Select publishing accounts.
- Approval history.
- Telegram connection status.

Synchronize web application and Telegram approval states.

Do not publish rejected or unapproved content when approval is required.

## 15. Auto Publisher

Support existing authorized integrations:

- Facebook Pages.
- TikTok.
- YouTube.

Include:

- Connected account manager.
- Platform selection.
- Platform-specific post settings.
- Post preview.
- Schedule publishing.
- Publish now.
- Publishing queue.
- Retry failed publishing.
- Publishing history.
- API error details.

Allow multiple social accounts, including my InfinitePlay brand.

Use official platform APIs and permitted publishing methods.

Never fake account connection or publishing success.

## 16. Master AI Agent and Production Autopilot

Build a visual workflow dashboard for:

Research → Content Plan → Fact Check → Script → Storyboard → Video → Voice → Sound → Quality Check → Approval → Publishing → Analytics.

Include:

- Start and stop automation.
- Daily content goals.
- Content categories.
- Language preferences.
- Platform preferences.
- Approval requirements.
- Scheduled production.
- Workflow execution history.
- Agent activity logs.
- Error recovery.
- Retry failed steps.
- Hardware-aware job scheduling.

Display actual workflow states from the backend.

## 17. AI Model Manager

Build a model management page.

Show:

- Model name.
- Model version.
- Installed status.
- Download size.
- Disk usage.
- RAM requirements.
- VRAM requirements.
- Supported languages.
- License information.
- Commercial usage restrictions.
- Download progress.
- Model health.
- Hardware compatibility.

Actions:

- Install.
- Pause download when supported.
- Resume download when supported.
- Remove with confirmation.
- Load model.
- Unload model.
- Test model.
- Select default model.

Never download large models automatically without checking compatibility and available disk space.

## 18. Dynamic Hardware Optimization

My current computer:

- Windows 11.
- Intel Core i5-12450H.
- 16 GB RAM.
- NVIDIA GeForce RTX 2050.
- 4 GB VRAM.
- Approximately 477 GB total storage.
- Docker Desktop.
- Python backend.

Do not hardcode these specifications as permanent limits.

Automatically detect:

- CPU model and cores.
- Available RAM.
- GPU model.
- GPU VRAM.
- CUDA availability.
- Free disk space.
- Docker resource limits.
- Available AI models.

Create performance profiles:

- Auto.
- CPU Only.
- Low VRAM.
- Balanced.
- High Performance.

Automatically recommend a compatible profile.

Implement:

- Resource-aware job queues.
- Limited concurrent heavy AI tasks.
- Model unloading after use.
- Memory cleanup.
- Temporary file cleanup.
- Disk space validation.
- Safe cancellation.
- Chunked video processing.
- FFmpeg hardware acceleration when supported.
- CPU fallback when supported.
- Low-resolution preview rendering.
- Lazy loading.

Never pretend that optimization makes an incompatible large model runnable.

Support future computer upgrades without requiring a redesign.

## 19. Frontend Architecture

Inspect the existing frontend framework first.

Create reusable components for:

- AppShell.
- Sidebar.
- Topbar.
- Button.
- Card.
- Dialog.
- Dropdown.
- Tabs.
- DataTable.
- VideoPlayer.
- Timeline.
- AudioWaveform.
- FileUploader.
- JobProgress.
- StatusIndicator.
- ResourceMonitor.
- EmptyState.
- ErrorState.
- LoadingSkeleton.
- ToastNotification.
- ConfirmationDialog.

Centralize:

- Theme tokens.
- API client.
- Authentication.
- Error handling.
- Internationalization.
- Application state.
- Route definitions.
- Type definitions.

Use existing backend contracts wherever possible.

## 20. English and Khmer Localization

Implement proper internationalization.

- Every menu and label must support English and Khmer.
- Store translations in dedicated locale files.
- Avoid hardcoded UI text.
- Support Khmer Unicode correctly.
- Ensure Khmer fonts render properly.
- Test long Khmer labels and responsive layouts.
- Preserve user language preference.
- Remove Thai from language selection.

## 21. Backend Integration

Audit every existing API endpoint.

Create an inventory mapping:

UI feature → Backend endpoint → Implementation status → Test result.

For every feature, classify it as:

- Fully working.
- Partially working.
- Missing.
- Hardware incompatible.
- External authorization required.

Connect working APIs.

Implement missing functionality when feasible and within project scope.

Do not create fake production data.

Provide clear loading, error, retry and unavailable states.

## 22. Security and Data Protection

- Protect API credentials.
- Do not expose secrets in frontend code.
- Validate uploaded files.
- Sanitize filenames.
- Restrict filesystem access.
- Validate external video URLs.
- Protect against unauthorized API access.
- Require confirmation before destructive actions.
- Preserve existing project files and databases.
- Respect content rights and platform policies.

## 23. Testing Requirements

Run:

- Frontend unit tests.
- Backend unit tests.
- Integration tests.
- API tests.
- End-to-end browser tests.
- Existing regression tests.
- Production frontend build.
- Docker health checks.
- English and Khmer localization tests.
- Responsive layout tests.
- Hardware compatibility checks.

Use Playwright or the existing browser testing framework.

Capture real application screenshots for each completed page.

Test at:

- 1920 × 1080.
- 1440 × 900.
- 1366 × 768.
- 1280 × 720.
- Mobile viewport.

Check for:

- Broken navigation.
- Overflow.
- Broken buttons.
- Missing API connections.
- Console errors.
- Incorrect progress.
- Missing translations.
- Gradient styles.
- Memory leaks.

Fix issues before marking a feature complete.

## 24. Execution Plan

PHASE 1 — Repository audit and baseline testing.

PHASE 2 — Design system and reusable components.

PHASE 3 — Application shell and dashboard.

PHASE 4 — AI Reel Generator and AI Movie Studio.

PHASE 5 — Video editor, translator, voice studio and sound director.

PHASE 6 — Social assistant, approval center and auto publisher.

PHASE 7 — Master AI Agent and Production Autopilot.

PHASE 8 — Model manager and hardware optimization.

PHASE 9 — Localization and responsive design.

PHASE 10 — Integration, regression testing and visual verification.

PHASE 11 — Documentation and final delivery.

Work through all phases autonomously.

Do not stop after creating a plan.

Continue implementing and testing until the feasible scope is complete.

Ask me only when a destructive operation, external authorization, important architectural decision or genuinely blocking dependency requires my input.

## 25. Required Documentation

Create or update:

- AGENTS.md
- CLAUDE.md
- README.md
- docs/UI_UX_DESIGN_SYSTEM.md
- docs/FRONTEND_ARCHITECTURE.md
- docs/API_INTEGRATION_MAP.md
- docs/HARDWARE_OPTIMIZATION.md
- docs/IMPLEMENTATION_PROGRESS.md
- docs/TEST_REPORT.md
- docs/USER_GUIDE_EN.md
- docs/USER_GUIDE_KH.md

Store verified application screenshots in:

docs/screenshots/

Maintain implementation progress after every phase.

## 26. Definition of Done

The task is complete only when:

- The existing application runs successfully.
- The redesigned UI is implemented in actual code.
- All application UI colors are flat, without gradients.
- Existing working features remain functional.
- Navigation works.
- Supported AI tools connect to real backend services.
- English and Khmer work correctly.
- Hardware detection works.
- Unsupported features are clearly identified.
- Tests and builds are executed.
- Real screenshots are captured.
- Documentation is updated.
- No credentials are exposed.
- No paid or trial-only dependency is introduced.

## 27. Final Report

Provide:

1. Completed features.
2. Modified files.
3. UI screenshots.
4. API integration results.
5. Test results.
6. Hardware optimization results.
7. Remaining limitations.
8. Known issues.
9. Application startup commands.
10. Instructions for future maintenance.

START NOW.

First inspect my existing repository and reference images. Establish the baseline, create the implementation plan, then immediately begin the actual implementation.

Do not just explain what you would do. Modify the application, run it, test it and verify the results.