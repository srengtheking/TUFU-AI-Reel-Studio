# TUFU AI Reel Studio documentation

Start with the [README](../README.md). Coding agents read [AGENTS.md](../AGENTS.md) / [CLAUDE.md](../CLAUDE.md), then
[PROGRESS.md](../PROGRESS.md) and [NEXT_TASK.md](../NEXT_TASK.md) (these stay at the repository root).

Quick links: [setup](guides/SETUP_GUIDE.md) · [backup and migration](migration/MIGRATION_GUIDE.md) · [architecture](architecture/ARCHITECTURE.md) ·
[development](guides/DEVELOPMENT_GUIDE.md) · [test report](testing/TEST_REPORT.md) · [production status](testing/FINAL_PRODUCTION_STATUS.md)

## architecture

How the studio is built: architecture, structure, API, database, AI engine, hardware, security, providers, plans and refactoring reports.

- [AI_ENGINE_GUIDE.md](architecture/AI_ENGINE_GUIDE.md)
- [API_GUIDE.md](architecture/API_GUIDE.md)
- [ARCHITECTURE.md](architecture/ARCHITECTURE.md)
- [DATABASE_GUIDE.md](architecture/DATABASE_GUIDE.md)
- [HARDWARE_GUIDE.md](architecture/HARDWARE_GUIDE.md)
- [IMPLEMENTATION_PLAN.md](architecture/IMPLEMENTATION_PLAN.md)
- [LANGUAGE_SUPPORT_GUIDE.md](architecture/LANGUAGE_SUPPORT_GUIDE.md)
- [PROJECT_STRUCTURE.md](architecture/PROJECT_STRUCTURE.md)
- [PROVIDERS.md](architecture/PROVIDERS.md)
- [REFACTORING_REPORT.md](architecture/REFACTORING_REPORT.md)
- [SECURITY_GUIDE.md](architecture/SECURITY_GUIDE.md)

## features

One guide per studio feature (movie director, sound director, voice cleaner, voice cloning, agent, publisher, monetization, QC…).

- [AI_AGENT_GUIDE.md](features/AI_AGENT_GUIDE.md)
- [AI_MOVIE_DIRECTOR_GUIDE.md](features/AI_MOVIE_DIRECTOR_GUIDE.md)
- [AI_MOVIE_STUDIO_GUIDE.md](features/AI_MOVIE_STUDIO_GUIDE.md)
- [AI_SOUND_DIRECTOR_GUIDE.md](features/AI_SOUND_DIRECTOR_GUIDE.md)
- [AI_VOICE_CLEANER_GUIDE.md](features/AI_VOICE_CLEANER_GUIDE.md)
- [AUTO_PUBLISHER_GUIDE.md](features/AUTO_PUBLISHER_GUIDE.md)
- [FEATURES.md](features/FEATURES.md)
- [MONETIZATION_GUIDE.md](features/MONETIZATION_GUIDE.md)
- [PRODUCTION_AUTOPILOT_GUIDE.md](features/PRODUCTION_AUTOPILOT_GUIDE.md)
- [QUALITY_CONTROL_GUIDE.md](features/QUALITY_CONTROL_GUIDE.md)
- [REALISTIC_VIDEO_ENGINE_GUIDE.md](features/REALISTIC_VIDEO_ENGINE_GUIDE.md)
- [SEVEN_DAY_PRODUCTION_GUIDE.md](features/SEVEN_DAY_PRODUCTION_GUIDE.md)
- [URL_IMPORT.md](features/URL_IMPORT.md)
- [VOXCPM2_AUTO_CLONE_GUIDE.md](features/VOXCPM2_AUTO_CLONE_GUIDE.md)

## guides

Setup, user guides (English and Khmer), GPU, Telegram and social account setup, development and coding standards.

- [CODING_STANDARDS.md](guides/CODING_STANDARDS.md)
- [DEVELOPMENT_GUIDE.md](guides/DEVELOPMENT_GUIDE.md)
- [FREE_VIDEO_API_SETUP.md](guides/FREE_VIDEO_API_SETUP.md)
- [NVIDIA_GPU_SETUP_GUIDE.md](guides/NVIDIA_GPU_SETUP_GUIDE.md)
- [SETUP_GUIDE.md](guides/SETUP_GUIDE.md)
- [SOCIAL_ACCOUNT_SETUP.md](guides/SOCIAL_ACCOUNT_SETUP.md)
- [SOCIAL_MEDIA_SETUP.md](guides/SOCIAL_MEDIA_SETUP.md)
- [TELEGRAM_BOT_SETUP.md](guides/TELEGRAM_BOT_SETUP.md)
- [USER_GUIDE.md](guides/USER_GUIDE.md)
- [USER_GUIDE_KM.md](guides/USER_GUIDE_KM.md)

## migration

Moving the studio to a new computer: backup, encrypted transfer and restore.

- [MIGRATION_GUIDE.md](migration/MIGRATION_GUIDE.md)
- [NEW_COMPUTER_MIGRATION_GUIDE.md](migration/NEW_COMPUTER_MIGRATION_GUIDE.md)

## testing

Test reports, live acceptance results, benchmarks and the production status audit.

- [CINEMATIC_AUDIO_TEST_REPORT.md](testing/CINEMATIC_AUDIO_TEST_REPORT.md)
- [DIRECTOR_ACCEPTANCE_REPORT.md](testing/DIRECTOR_ACCEPTANCE_REPORT.md)
- [FINAL_PRODUCTION_STATUS.md](testing/FINAL_PRODUCTION_STATUS.md)
- [HARDWARE_BENCHMARK_REPORT.md](testing/HARDWARE_BENCHMARK_REPORT.md)
- [HARDWARE_OPTIMIZATION_STATUS.md](testing/HARDWARE_OPTIMIZATION_STATUS.md)
- [LANGUAGE_REMOVAL_TEST_REPORT.md](testing/LANGUAGE_REMOVAL_TEST_REPORT.md)
- [LIVE_INTEGRATION_STATUS.md](testing/LIVE_INTEGRATION_STATUS.md)
- [MOVIE_GENERATION_TEST_REPORT.md](testing/MOVIE_GENERATION_TEST_REPORT.md)
- [REALISTIC_MOVIE_TEST_REPORT.md](testing/REALISTIC_MOVIE_TEST_REPORT.md)
- [TELEGRAM_BOT_TEST_REPORT.md](testing/TELEGRAM_BOT_TEST_REPORT.md)
- [TEST_REPORT.md](testing/TEST_REPORT.md)
- [VIDEO_GENERATION_BENCHMARK.md](testing/VIDEO_GENERATION_BENCHMARK.md)
- [VIDEO_MODEL_COMPATIBILITY.md](testing/VIDEO_MODEL_COMPATIBILITY.md)
- [VOICE_EMOTION_STYLE_TEST_REPORT.md](testing/VOICE_EMOTION_STYLE_TEST_REPORT.md)
- [VOXCPM_VOICE_CLONE_TEST_REPORT.md](testing/VOXCPM_VOICE_CLONE_TEST_REPORT.md)

## tutorials

Khmer video tutorials (scripts, recording and rendering).

- [KHMER_VIDEO_TUTORIALS.md](tutorials/KHMER_VIDEO_TUTORIALS.md)

## user-guide

Printable user guides (DOCX/PDF) built by scripts/build_user_guide.js.

- [TUFU_User_Guide_EN.docx](user-guide/TUFU_User_Guide_EN.docx)
- [TUFU_User_Guide_EN.pdf](user-guide/TUFU_User_Guide_EN.pdf)
- [TUFU_User_Guide_KM.docx](user-guide/TUFU_User_Guide_KM.docx)
- [TUFU_User_Guide_KM.pdf](user-guide/TUFU_User_Guide_KM.pdf)

Documents were moved here from the repository root on 2026-12-10; file names did not change, so searching for a
name such as `TEST_REPORT.md` still finds it under `docs/`.
