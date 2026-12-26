# TUFU AI Reel Studio: user guide

Open http://localhost:8090 after you start the studio (`scripts\start-studio.ps1`). The studio runs on your own computer. ភាសាខ្មែរ: [USER_GUIDE_KH.md](USER_GUIDE_KH.md)

![Dashboard](screenshots/dashboard.png)

## Find your way

- The menu on the left has five groups. **Collapse menu** gives you more room.
- **EN / ខ្មែរ** at the top changes the language. The sun or moon changes light and dark.
- **Ctrl+K** searches pages, projects and media.
- The list icon at the top shows running jobs. Jobs continue when you leave a page or close the browser.

## Make a reel

1. Open **Reel Generator**.
2. Type a topic, or choose **My script** and paste your own text. Leave an empty line between scenes.
3. Choose language and length. The tabs on the right set pictures, voice, captions, music and look.
4. Press **Generate reel**. The steps below show what is happening.
5. Watch the result, then **Download** it or **Open in editor**.

Want to check the words first? Press **Write the script first**, or use **AI Script Writer**.

## Edit a video

![Video editor](screenshots/video-editor.png)

- Upload or click media on the left to add it after the selected scene.
- Drag a scene to move it. Drag its edges to make it shorter or longer.
- **S** splits at the red line, **Delete** removes, **Ctrl+Z** undoes, **Space** plays.
- The panel on the right changes crop, zoom, rotation, speed, text, voice, captions and music.
- Your work is saved in this browser while you edit.
- The picture in the middle is a draft. **Accurate preview** renders a fast version with voice and transitions. **Export video** makes the final file.

## Translate a video

1. Open **AI Video Translator** and choose a finished reel or an uploaded video. Uploaded videos need Whisper, or your own SRT/VTT file.
2. Press **Translate**.
3. Read every line. A line marked in red contains letters of another language: correct it.
4. Choose a new voice or subtitles only, then press **Make the translated video**.

Small local models make mistakes, above all in Khmer. Always let a Khmer reader check the text.

## Publish

Nothing is published before you approve it.

1. Connect your account under **Connected accounts**.
2. Open a finished video and press **Prepare for publishing**.
3. Open **Approval Center**. Watch the video, then approve, edit, reject, or ask for a new version.

You can do the same from Telegram when the bot is set up.

## Movie permissions

Save your movie as a project, then answer **Project permissions** once. All movie pages use the same answer. You can look at it or take it back under **Settings → Project permissions**. Copying a person's voice and publishing are always asked separately.

## Models and your computer

**AI Model Manager** shows which models are installed, how large they are and whether they fit your computer. Nothing is downloaded until you confirm the size. **System monitor** shows the load of your computer.

## When something goes wrong

| You see | Do this |
|---|---|
| Server offline | Run `scripts\start-studio.ps1` again |
| A failed job | Open it in **Job queue**, read the message, press **Retry** |
| No AI video provider ready | Use pictures or stock, or set up ComfyUI (see LOCAL_GPU_SETUP.md) |
| The drive is almost full | Delete old projects, or move the data folder |
