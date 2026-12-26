# Project permissions

The studio asks once for each saved movie project. The answer is stored in the database and every step reads it there.

| Permission | Allows |
|---|---|
| Movie (`media`) | working on the picture, sound and performances: detection, voices, rendering, episodes |
| Gemini (`cloud`) | sending the dialogue and story notes to Google Gemini |
| Online voices (`speech`) | sending Khmer lines to the free Edge voices |

**Asked separately, never part of this:** copying a real person's voice (for each character, with a written statement), rights for publishing, and Telegram approval. Production Mode also keeps its own switch.

## Use
- The panel **Project permissions** is on Translator, AI Movie Khmer Dubbing, Episodes and Character voices. After the answer only one line stays. **Look or change** opens it again.
- The box stays open after the first answer until **Done**, so the other two can be answered as well.
- **Settings → Project permissions** lists all movies. A permission can be taken back there.
- A video that is not saved as a movie project still asks each time. Save the project to be asked once.
- Projects made before this feature have no record. They are asked once; nothing is approved for the owner.

## When it is asked again
- The original movie changed. A permission belongs to the video, its checksum and its file size. A file replaced on disk by hand with exactly the same size is not noticed.
- A copy of a project, or another video, is a new project.
- After it was taken back.

Taking a permission back puts queued and running jobs that need it on hold; short jobs without a pause (track list, speaker suggestions, transcription) are cancelled. A text request that is already on its way cannot be called back, and reading the text in the picture finishes in the Windows helper. Finished videos, voices and texts stay. A held job continues with **Resume** after the permission is given again.

## For developers
- Table `dub_permissions` (project, kind, asset, source, owner, granted, revoked). Rows are never overwritten, so the history stays. Code: `app/assistant/permissions.py`.
- `permissions.check_job` runs in `JobRepo.create` and again when the worker starts a job, so an old, scheduled or resumed job cannot pass. Requests that answer at once call `permissions.require`.
- A new job kind for movie projects goes into `permissions.JOBS`, and into `needs` when it uses Gemini or online voices. It must carry `project_id` or `permission_project`.
- `authorized: true` in a request stays necessary, but with a project it is never enough. Requests without a project keep the old rule.
- Not covered on purpose: `episode_plan`, which only looks for places to cut.
- API: `GET /api/assistant/dubbing-projects/all/permissions`, `GET /{project}/permissions`, `PUT /{project}/permissions/{kind}` with `{"confirmed": true}`, `DELETE /{project}/permissions/{kind}`.
- Pages use `usePermissions(project)`; `need(kind)` asks once and saves.
- Tests: `tests/test_permissions.py`, `tests/test_production.py`, `frontend/tests/e2e/permissions.spec.mjs`. Other tests run with confirmed permissions (`confirmed_projects` in `tests/conftest.py`).
