"""SQLite connection helpers and schema migrations."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import Settings

MIGRATIONS: list[str] = [
    # v1: durable job queue + asset library
    """
    CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL,
        progress INTEGER NOT NULL DEFAULT 0,
        message TEXT NOT NULL DEFAULT '',
        params TEXT NOT NULL DEFAULT '{}',
        result TEXT NOT NULL DEFAULT '{}',
        outputs TEXT NOT NULL DEFAULT '[]',
        error TEXT NOT NULL DEFAULT '',
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 2,
        cancel_requested INTEGER NOT NULL DEFAULT 0,
        worker_id TEXT,
        heartbeat_at REAL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        started_at REAL,
        finished_at REAL,
        legacy_dir TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, created_at);
    CREATE TABLE IF NOT EXISTS assets (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        filename TEXT NOT NULL,
        original_name TEXT NOT NULL DEFAULT '',
        mime TEXT NOT NULL DEFAULT '',
        bytes INTEGER NOT NULL DEFAULT 0,
        width INTEGER,
        height INTEGER,
        duration REAL,
        has_audio INTEGER NOT NULL DEFAULT 0,
        source TEXT NOT NULL DEFAULT 'user-upload',
        license TEXT NOT NULL DEFAULT 'user-owned',
        sha256 TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_assets_kind ON assets(kind, created_at);
    """,
    # v2: content calendar / export metadata
    """
    ALTER TABLE jobs ADD COLUMN scheduled_for TEXT NOT NULL DEFAULT '';
    ALTER TABLE jobs ADD COLUMN notes TEXT NOT NULL DEFAULT '';
    """,
    # v3: provenance for stock / AI-generated assets and keyword tags for library matching
    """
    ALTER TABLE assets ADD COLUMN origin TEXT NOT NULL DEFAULT '';
    ALTER TABLE assets ADD COLUMN attribution TEXT NOT NULL DEFAULT '';
    ALTER TABLE assets ADD COLUMN tags TEXT NOT NULL DEFAULT '';
    CREATE INDEX IF NOT EXISTS idx_assets_origin ON assets(origin);
    """,
    # v4: reusable voice presets (Edge voice, VoxCPM2 voice design / emotion / authorised cloning)
    """
    CREATE TABLE IF NOT EXISTS voice_presets (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        engine TEXT NOT NULL,              -- edge | voxcpm
        lang TEXT NOT NULL DEFAULT 'any',  -- en | km | any
        edge_voice TEXT NOT NULL DEFAULT '',
        rate INTEGER NOT NULL DEFAULT 0,
        design TEXT NOT NULL DEFAULT '',   -- VoxCPM voice description, e.g. "warm young female voice"
        emotion TEXT NOT NULL DEFAULT '',
        ref_asset_id TEXT,                 -- reference audio for cloning (library asset)
        ref_text TEXT NOT NULL DEFAULT '', -- exact transcript of the reference (optional, better similarity)
        consent TEXT NOT NULL DEFAULT '',  -- consent statement recorded for a cloned voice
        consent_at REAL,
        cfg REAL NOT NULL DEFAULT 2.0,
        steps INTEGER NOT NULL DEFAULT 10,
        seed INTEGER,
        created_at REAL NOT NULL,
        FOREIGN KEY (ref_asset_id) REFERENCES assets(id) ON DELETE RESTRICT
    );
    """,
    # v5: AI video generation, provider settings, social publishing, scheduler, topics, analytics
    """
    CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL DEFAULT '',
        secret INTEGER NOT NULL DEFAULT 0,
        updated_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS provider_state (
        provider TEXT PRIMARY KEY,
        enabled INTEGER NOT NULL DEFAULT 1,
        last_ok_at REAL,
        last_error TEXT NOT NULL DEFAULT '',
        last_error_at REAL
    );
    CREATE TABLE IF NOT EXISTS provider_usage (
        provider TEXT NOT NULL,
        day TEXT NOT NULL,
        requests INTEGER NOT NULL DEFAULT 0,
        cost_usd REAL NOT NULL DEFAULT 0,
        PRIMARY KEY (provider, day)
    );
    CREATE TABLE IF NOT EXISTS video_generations (
        id TEXT PRIMARY KEY,
        job_id TEXT,
        provider TEXT NOT NULL,
        model TEXT NOT NULL,
        mode TEXT NOT NULL,
        prompt TEXT NOT NULL DEFAULT '',
        params TEXT NOT NULL DEFAULT '{}',
        source_asset_id TEXT,
        cache_key TEXT NOT NULL,
        remote_id TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL,
        cost_usd_est REAL,
        cost_usd REAL,
        asset_id TEXT,
        license TEXT NOT NULL DEFAULT '',
        error TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        finished_at REAL
    );
    CREATE INDEX IF NOT EXISTS idx_vgen_cache ON video_generations(cache_key, status);
    CREATE TABLE IF NOT EXISTS social_accounts (
        id TEXT PRIMARY KEY,
        platform TEXT NOT NULL,
        remote_id TEXT NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        avatar_url TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL DEFAULT 'user',
        parent_id TEXT,
        token_enc TEXT NOT NULL DEFAULT '',
        refresh_enc TEXT NOT NULL DEFAULT '',
        token_expires_at REAL,
        refresh_expires_at REAL,
        scopes TEXT NOT NULL DEFAULT '',
        extra TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'connected',
        last_error TEXT NOT NULL DEFAULT '',
        last_published_at REAL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE (platform, remote_id)
    );
    CREATE TABLE IF NOT EXISTS oauth_states (
        state TEXT PRIMARY KEY,
        platform TEXT NOT NULL,
        verifier TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS publish_jobs (
        id TEXT PRIMARY KEY,
        video_job_id TEXT NOT NULL,
        video_file TEXT NOT NULL DEFAULT 'reel.mp4',
        platform TEXT NOT NULL,
        account_id TEXT NOT NULL,
        status TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '',
        hashtags TEXT NOT NULL DEFAULT '',
        privacy TEXT NOT NULL DEFAULT '',
        options TEXT NOT NULL DEFAULT '{}',
        scheduled_at REAL,
        approved_at REAL,
        idempotency_key TEXT NOT NULL UNIQUE,
        remote_id TEXT NOT NULL DEFAULT '',
        remote_url TEXT NOT NULL DEFAULT '',
        progress INTEGER NOT NULL DEFAULT 0,
        message TEXT NOT NULL DEFAULT '',
        error TEXT NOT NULL DEFAULT '',
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 4,
        next_attempt_at REAL,
        locked_by TEXT,
        locked_at REAL,
        state TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        published_at REAL
    );
    CREATE INDEX IF NOT EXISTS idx_publish_status ON publish_jobs(status, scheduled_at);
    CREATE TABLE IF NOT EXISTS schedules (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 0,
        config TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS schedule_runs (
        id TEXT PRIMARY KEY,
        schedule_id TEXT NOT NULL,
        slot_key TEXT NOT NULL,
        slot_at REAL NOT NULL,
        topic TEXT NOT NULL DEFAULT '',
        job_id TEXT,
        status TEXT NOT NULL,
        message TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE (schedule_id, slot_key)
    );
    CREATE TABLE IF NOT EXISTS content_topics (
        id TEXT PRIMARY KEY,
        category TEXT NOT NULL DEFAULT '',
        lang TEXT NOT NULL DEFAULT 'en',
        topic TEXT NOT NULL,
        norm TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT '',
        job_id TEXT,
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_topics_norm ON content_topics(norm);
    CREATE TABLE IF NOT EXISTS analytics (
        id TEXT PRIMARY KEY,
        publish_job_id TEXT NOT NULL,
        fetched_at REAL NOT NULL,
        metrics TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX IF NOT EXISTS idx_analytics_pub ON analytics(publish_job_id, fetched_at)
    """,
    # v6: free-quota tracking and quota pauses (a paused job stays queued until not_before)
    """
    ALTER TABLE jobs ADD COLUMN not_before REAL;
    CREATE TABLE IF NOT EXISTS quota_state (
        provider TEXT PRIMARY KEY,
        window_start REAL,
        used_s REAL NOT NULL DEFAULT 0,
        exhausted_until REAL,
        note TEXT NOT NULL DEFAULT ''
    );
    """,
    # v7: video link imports (download history + duplicate URL detection; URLs stored normalized, shown redacted)
    """
    CREATE TABLE IF NOT EXISTS imports (
        id TEXT PRIMARY KEY,
        url_key TEXT NOT NULL UNIQUE,
        url TEXT NOT NULL DEFAULT '',
        display_url TEXT NOT NULL DEFAULT '',
        platform TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'new',
        title TEXT NOT NULL DEFAULT '',
        asset_id TEXT,
        job_id TEXT,
        error TEXT NOT NULL DEFAULT '',
        meta TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_imports_updated ON imports(updated_at);
    CREATE INDEX IF NOT EXISTS idx_assets_sha ON assets(sha256);
    """,
    # v8: AI assistant (saved post metadata per video, paid-promotion plans, chat history)
    """
    CREATE TABLE IF NOT EXISTS video_meta (
        job_id TEXT NOT NULL,
        file TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}',
        updated_at REAL NOT NULL,
        PRIMARY KEY (job_id, file)
    );
    CREATE TABLE IF NOT EXISTS paid_plans (
        id TEXT PRIMARY KEY,
        platform TEXT NOT NULL,
        job_id TEXT NOT NULL,
        file TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'draft',
        budget_usd REAL NOT NULL DEFAULT 0,
        days INTEGER NOT NULL DEFAULT 1,
        data TEXT NOT NULL DEFAULT '{}',
        approved_budget_usd REAL,
        approved_at REAL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS assistant_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL
    );
    """,
    # v9: automatic metrics refresh bookkeeping and stored weekly reports
    """
    CREATE TABLE IF NOT EXISTS analytics_refresh (
        publish_job_id TEXT PRIMARY KEY,
        last_attempt REAL NOT NULL,
        last_error TEXT NOT NULL DEFAULT '',
        failures INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS weekly_reports (
        week_start TEXT PRIMARY KEY,
        created_at REAL NOT NULL,
        auto INTEGER NOT NULL DEFAULT 0,
        data TEXT NOT NULL DEFAULT '{}'
    );
    """,
    # v10: per-day API quota ledger (YouTube Trend Finder)
    """
    CREATE TABLE IF NOT EXISTS api_quota (
        day TEXT NOT NULL,
        api TEXT NOT NULL,
        units INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (day, api)
    );
    """,
    # v11: comment reply assistant (comments of your own published videos; replies only after approval)
    """
    CREATE TABLE IF NOT EXISTS comments (
        id TEXT PRIMARY KEY,
        platform TEXT NOT NULL,
        publish_job_id TEXT NOT NULL,
        video_id TEXT NOT NULL,
        thread_id TEXT NOT NULL,
        author TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL DEFAULT '',
        like_count INTEGER,
        reply_count INTEGER,
        published_at REAL,
        fetched_at REAL NOT NULL,
        kind TEXT NOT NULL DEFAULT 'other',
        lang TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'new',
        draft TEXT NOT NULL DEFAULT '',
        draft_basis TEXT NOT NULL DEFAULT '',
        reply_id TEXT NOT NULL DEFAULT '',
        reply_text TEXT NOT NULL DEFAULT '',
        replied_at REAL,
        error TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_comments_status ON comments(status, published_at);
    CREATE TABLE IF NOT EXISTS comment_fetch (
        publish_job_id TEXT PRIMARY KEY,
        last_fetch REAL NOT NULL,
        last_error TEXT NOT NULL DEFAULT ''
    );
    """,
    # v12: research results with sources/evidence, content plans and their items
    """
    CREATE TABLE IF NOT EXISTS research_items (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        query TEXT NOT NULL DEFAULT '',
        lang TEXT NOT NULL DEFAULT '',
        data TEXT NOT NULL DEFAULT '{}',
        sources TEXT NOT NULL DEFAULT '[]',
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_research_kind ON research_items(kind, created_at);
    CREATE TABLE IF NOT EXISTS content_plans (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL DEFAULT '',
        config TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS plan_items (
        id TEXT PRIMARY KEY,
        plan_id TEXT NOT NULL,
        day TEXT NOT NULL,
        time TEXT NOT NULL DEFAULT '',
        platforms TEXT NOT NULL DEFAULT '[]',
        category TEXT NOT NULL DEFAULT '',
        topic TEXT NOT NULL,
        audience TEXT NOT NULL DEFAULT '',
        lang TEXT NOT NULL DEFAULT 'en',
        seconds INTEGER NOT NULL DEFAULT 30,
        hook TEXT NOT NULL DEFAULT '',
        script TEXT NOT NULL DEFAULT '',
        storyboard TEXT NOT NULL DEFAULT '{}',
        visuals TEXT NOT NULL DEFAULT '[]',
        sources TEXT NOT NULL DEFAULT '[]',
        topic_source TEXT NOT NULL DEFAULT '',
        duplicate_of TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'planned',
        job_id TEXT,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_plan_items ON plan_items(plan_id, day, time);
    """,
    # v13: rights confirmations for imported footage, perceptual frame hashes for near-duplicate checks
    """
    CREATE TABLE IF NOT EXISTS rights_confirmations (
        job_id TEXT NOT NULL,
        file TEXT NOT NULL,
        basis TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        PRIMARY KEY (job_id, file)
    );
    CREATE TABLE IF NOT EXISTS video_fingerprints (
        job_id TEXT NOT NULL,
        file TEXT NOT NULL,
        fp TEXT NOT NULL,
        hashes TEXT NOT NULL DEFAULT '[]',
        created_at REAL NOT NULL,
        PRIMARY KEY (job_id, file)
    );
    """,
    # v14: monetization numbers you entered/imported and the revenue ledger (actual / reported / estimate)
    """
    CREATE TABLE IF NOT EXISTS monetization_metrics (
        metric TEXT PRIMARY KEY,
        value REAL NOT NULL,
        source TEXT NOT NULL DEFAULT 'manual',
        as_of TEXT NOT NULL DEFAULT '',
        updated_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS revenue_entries (
        id TEXT PRIMARY KEY,
        day TEXT NOT NULL,
        platform TEXT NOT NULL DEFAULT '',
        account TEXT NOT NULL DEFAULT '',
        video_job_id TEXT NOT NULL DEFAULT '',
        video_title TEXT NOT NULL DEFAULT '',
        lang TEXT NOT NULL DEFAULT '',
        category TEXT NOT NULL DEFAULT '',
        type TEXT NOT NULL,
        status TEXT NOT NULL,
        amount REAL NOT NULL,
        currency TEXT NOT NULL DEFAULT 'USD',
        note TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'manual',
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_revenue_day ON revenue_entries(day);
    """,
    # v15: default languages per social account (kept apart from OAuth data, so reconnecting keeps them)
    """
    ALTER TABLE social_accounts ADD COLUMN langs TEXT NOT NULL DEFAULT '';
    """,
    # v16: custom vocabulary / name + pronunciation dictionary, and human language review of finished videos
    """
    CREATE TABLE IF NOT EXISTS lexicon (
        id TEXT PRIMARY KEY,
        lang TEXT NOT NULL,
        term TEXT NOT NULL,
        spoken TEXT NOT NULL DEFAULT '',
        variants TEXT NOT NULL DEFAULT '[]',
        kind TEXT NOT NULL DEFAULT 'vocab',
        note TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE (lang, term)
    );
    CREATE TABLE IF NOT EXISTS language_reviews (
        job_id TEXT NOT NULL,
        file TEXT NOT NULL,
        status TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        fingerprint TEXT NOT NULL DEFAULT '',
        reviewed_at REAL NOT NULL,
        PRIMARY KEY (job_id, file)
    );
    """,
    # v17: Master Agent (daily runs, tasks with atomic claims, decision/audit log), notifications, daily business
    # reports, payout setup per platform account and payout records (kept apart from revenue: never double-counted)
    """
    CREATE TABLE IF NOT EXISTS agent_runs (
        id TEXT PRIMARY KEY,
        day TEXT NOT NULL UNIQUE,
        status TEXT NOT NULL,
        plan_id TEXT NOT NULL DEFAULT '',
        config TEXT NOT NULL DEFAULT '{}',
        message TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS agent_tasks (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        key TEXT NOT NULL,
        seq INTEGER NOT NULL,
        agent TEXT NOT NULL,
        kind TEXT NOT NULL,
        item_id TEXT NOT NULL DEFAULT '',
        after TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 3,
        next_at REAL NOT NULL DEFAULT 0,
        output TEXT NOT NULL DEFAULT '{}',
        error TEXT NOT NULL DEFAULT '',
        started_at REAL,
        finished_at REAL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE (run_id, key)
    );
    CREATE INDEX IF NOT EXISTS idx_agent_tasks_run ON agent_tasks(run_id, seq);
    CREATE TABLE IF NOT EXISTS agent_decisions (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL DEFAULT '',
        item_id TEXT NOT NULL DEFAULT '',
        agent TEXT NOT NULL,
        action TEXT NOT NULL,
        summary TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_agent_decisions_time ON agent_decisions(created_at);
    CREATE TABLE IF NOT EXISTS notifications (
        id TEXT PRIMARY KEY,
        key TEXT NOT NULL UNIQUE,
        level TEXT NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL DEFAULT '',
        link TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        read_at REAL
    );
    CREATE TABLE IF NOT EXISTS daily_reports (
        day TEXT PRIMARY KEY,
        data TEXT NOT NULL,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS payout_profiles (
        id TEXT PRIMARY KEY,
        platform TEXT NOT NULL,
        account TEXT NOT NULL DEFAULT '',
        method TEXT NOT NULL DEFAULT 'unknown',
        masked_ref TEXT NOT NULL DEFAULT '',
        currency TEXT NOT NULL DEFAULT 'USD',
        status TEXT NOT NULL DEFAULT 'not_started',
        note TEXT NOT NULL DEFAULT '',
        checked_on TEXT NOT NULL DEFAULT '',
        updated_at REAL NOT NULL,
        UNIQUE (platform, account)
    );
    CREATE TABLE IF NOT EXISTS payouts (
        id TEXT PRIMARY KEY,
        platform TEXT NOT NULL,
        account TEXT NOT NULL DEFAULT '',
        period TEXT NOT NULL DEFAULT '',
        amount REAL NOT NULL,
        currency TEXT NOT NULL DEFAULT 'USD',
        status TEXT NOT NULL,
        paid_on TEXT NOT NULL DEFAULT '',
        masked_ref TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    """,
    # v18: publishing approvals (video revisions, approval requests per revision, per-post targets bound to a fingerprint
    # of video + metadata + account + settings, decision log) and the Telegram bot (paired users, outbox, processed
    # updates, one-shot callback tokens, pending text input, polling lease)
    """
    CREATE TABLE IF NOT EXISTS video_revisions (
        id TEXT PRIMARY KEY,
        video_job_id TEXT NOT NULL,
        video_file TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        size INTEGER NOT NULL DEFAULT 0,
        info TEXT NOT NULL DEFAULT '{}',
        parent_id TEXT NOT NULL DEFAULT '',
        reason TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        UNIQUE(video_job_id, video_file, content_hash)
    );
    CREATE TABLE IF NOT EXISTS approval_requests (
        id TEXT PRIMARY KEY,
        revision_id TEXT NOT NULL,
        video_job_id TEXT NOT NULL,
        video_file TEXT NOT NULL,
        status TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT '',
        plan_item_id TEXT NOT NULL DEFAULT '',
        meta_rev INTEGER NOT NULL DEFAULT 1,
        reason TEXT NOT NULL DEFAULT '',
        reason_note TEXT NOT NULL DEFAULT '',
        expires_at REAL,
        reminded_at REAL,
        decided_by TEXT NOT NULL DEFAULT '',
        decided_at REAL,
        superseded_by TEXT NOT NULL DEFAULT '',
        data TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_appr_status ON approval_requests(status, expires_at);
    CREATE INDEX IF NOT EXISTS idx_appr_video ON approval_requests(video_job_id, video_file);
    CREATE TABLE IF NOT EXISTS approval_targets (
        id TEXT PRIMARY KEY,
        approval_id TEXT NOT NULL,
        publish_job_id TEXT NOT NULL,
        platform TEXT NOT NULL,
        account_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        fingerprint TEXT NOT NULL DEFAULT '',
        approved_by TEXT NOT NULL DEFAULT '',
        approved_at REAL,
        settings TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        UNIQUE(approval_id, publish_job_id)
    );
    CREATE INDEX IF NOT EXISTS idx_appr_target_post ON approval_targets(publish_job_id);
    CREATE TABLE IF NOT EXISTS approval_decisions (
        id TEXT PRIMARY KEY,
        approval_id TEXT NOT NULL,
        target_id TEXT NOT NULL DEFAULT '',
        action TEXT NOT NULL,
        actor TEXT NOT NULL,
        revision_id TEXT NOT NULL DEFAULT '',
        content_hash TEXT NOT NULL DEFAULT '',
        meta_rev INTEGER NOT NULL DEFAULT 0,
        fingerprint TEXT NOT NULL DEFAULT '',
        detail TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_appr_dec ON approval_decisions(approval_id, created_at);
    CREATE TABLE IF NOT EXISTS tg_users (
        user_id TEXT PRIMARY KEY,
        chat_id TEXT NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'active',
        paired_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS tg_outbox (
        id TEXT PRIMARY KEY,
        key TEXT NOT NULL UNIQUE,
        chat_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        payload TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        attempts INTEGER NOT NULL DEFAULT 0,
        next_at REAL NOT NULL DEFAULT 0,
        approval_id TEXT NOT NULL DEFAULT '',
        message_id TEXT NOT NULL DEFAULT '',
        error TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        sent_at REAL
    );
    CREATE INDEX IF NOT EXISTS idx_tg_outbox ON tg_outbox(status, next_at);
    CREATE TABLE IF NOT EXISTS tg_updates (
        update_id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL DEFAULT '',
        user_id TEXT NOT NULL DEFAULT '',
        result TEXT NOT NULL DEFAULT '',
        processed_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS tg_callbacks (
        token TEXT PRIMARY KEY,
        approval_id TEXT NOT NULL DEFAULT '',
        action TEXT NOT NULL,
        arg TEXT NOT NULL DEFAULT '',
        chat_id TEXT NOT NULL DEFAULT '',
        meta_rev INTEGER NOT NULL DEFAULT 0,
        one_shot INTEGER NOT NULL DEFAULT 1,
        used_at REAL,
        expires_at REAL NOT NULL,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS tg_pending_input (
        chat_id TEXT PRIMARY KEY,
        approval_id TEXT NOT NULL DEFAULT '',
        field TEXT NOT NULL,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS tg_lease (
        name TEXT PRIMARY KEY,
        holder TEXT NOT NULL,
        heartbeat REAL NOT NULL
    );
    INSERT OR IGNORE INTO app_settings (key, value, secret, updated_at) VALUES ('approvals_since', CAST(strftime('%s','now') AS TEXT), 0, strftime('%s','now'))
    """,
    # v19: AI Movie Studio — projects, versioned screenplays with scenes, persistent story memory
    """
    CREATE TABLE IF NOT EXISTS movie_projects (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL DEFAULT '',
        idea TEXT NOT NULL DEFAULT '',
        genre TEXT NOT NULL DEFAULT '',
        lang TEXT NOT NULL DEFAULT 'km',
        audience TEXT NOT NULL DEFAULT '',
        minutes REAL NOT NULL DEFAULT 3,
        style TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL DEFAULT 'movie',
        universe TEXT NOT NULL DEFAULT '',
        season INTEGER NOT NULL DEFAULT 0,
        episode INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'draft',
        config TEXT NOT NULL DEFAULT '{}',
        screenplay_version INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS movie_screenplays (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES movie_projects(id),
        version INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'generating',
        source TEXT NOT NULL DEFAULT '',
        data TEXT NOT NULL DEFAULT '{}',
        notes TEXT NOT NULL DEFAULT '[]',
        job_id TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE (project_id, version)
    );
    CREATE TABLE IF NOT EXISTS movie_scenes (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES movie_projects(id),
        version INTEGER NOT NULL,
        seq INTEGER NOT NULL,
        act INTEGER NOT NULL DEFAULT 1,
        chapter INTEGER NOT NULL DEFAULT 1,
        data TEXT NOT NULL DEFAULT '{}',
        edited INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE (project_id, version, seq)
    );
    CREATE TABLE IF NOT EXISTS story_memory (
        id TEXT PRIMARY KEY,
        universe TEXT NOT NULL,
        kind TEXT NOT NULL,
        key TEXT NOT NULL,
        value TEXT NOT NULL DEFAULT '{}',
        source TEXT NOT NULL DEFAULT '',
        updated_at REAL NOT NULL,
        UNIQUE (universe, kind, key)
    );
    CREATE INDEX IF NOT EXISTS idx_story_memory ON story_memory(universe, kind)
    """,
    # v20: AI Movie Studio — character library per universe (look, reference sheet, voice)
    """
    CREATE TABLE IF NOT EXISTS movie_characters (
        id TEXT PRIMARY KEY,
        universe TEXT NOT NULL,
        name TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'character',
        data TEXT NOT NULL DEFAULT '{}',
        voice TEXT NOT NULL DEFAULT '{}',
        reference TEXT NOT NULL DEFAULT '{}',
        source TEXT NOT NULL DEFAULT '',
        edited INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE (universe, name)
    );
    CREATE INDEX IF NOT EXISTS idx_movie_characters ON movie_characters(universe)
    """,
    # v21: AI Movie Studio — storyboard versions (one frame per scene; scene render state kept per frame)
    """
    CREATE TABLE IF NOT EXISTS movie_storyboards (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        screenplay_version INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'draft',
        settings TEXT NOT NULL DEFAULT '{}',
        frames TEXT NOT NULL DEFAULT '[]',
        notes TEXT NOT NULL DEFAULT '[]',
        job_id TEXT NOT NULL DEFAULT '',
        rough_cut TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE (project_id, version)
    );
    CREATE INDEX IF NOT EXISTS idx_movie_storyboards ON movie_storyboards(project_id)
    """,
    # v22: AI Movie Studio — finished movie per storyboard version (titles, music mix, subtitles), keyed by quality
    """
    ALTER TABLE movie_storyboards ADD COLUMN movie TEXT NOT NULL DEFAULT '{}';
    """,
    # v23: Realistic AI video engine — productions (a prompt or a movie storyboard) with their shot list, every
    # generation attempt, motion-check results and owner decisions
    """
    CREATE TABLE IF NOT EXISTS real_productions (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'prompt',
        project_id TEXT NOT NULL DEFAULT '',
        storyboard_version INTEGER NOT NULL DEFAULT 0,
        mode TEXT NOT NULL DEFAULT 'REALISTIC_VIDEO',
        status TEXT NOT NULL DEFAULT 'planned',
        settings TEXT NOT NULL DEFAULT '{}',
        shots TEXT NOT NULL DEFAULT '[]',
        notes TEXT NOT NULL DEFAULT '[]',
        job_id TEXT NOT NULL DEFAULT '',
        result TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_real_productions_project ON real_productions(project_id)
    """,
    # v24: owner review of each finished movie piece (movie, trailer, reels, posters), bound to the file's content
    """
    CREATE TABLE IF NOT EXISTS movie_reviews (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        rkey TEXT NOT NULL,
        piece TEXT NOT NULL,
        file TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'waiting',
        requested_by TEXT NOT NULL DEFAULT '',
        decided_by TEXT NOT NULL DEFAULT '',
        reason TEXT NOT NULL DEFAULT '',
        info TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        decided_at REAL
    );
    CREATE INDEX IF NOT EXISTS idx_movie_reviews_piece ON movie_reviews(project_id, version, rkey, piece)
    """,
    # v25: AI Voice Cleaner runs (original asset -> cleaned reference asset; files cached under voiceclean/<key>)
    """
    CREATE TABLE IF NOT EXISTS voice_cleanings (
        id TEXT PRIMARY KEY,
        asset_id TEXT NOT NULL,
        cache_key TEXT NOT NULL,
        options TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'queued',
        job_id TEXT NOT NULL DEFAULT '',
        ref_asset_id TEXT NOT NULL DEFAULT '',
        result TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_voice_cleanings_asset ON voice_cleanings(asset_id, created_at)
    """,
    # v26: automatic voice profiles (analysis, emotion, style, preview, quality) stored on the Voice Library preset
    """
    ALTER TABLE voice_presets ADD COLUMN profile TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE voice_presets ADD COLUMN delivery TEXT NOT NULL DEFAULT 'preserve';
    ALTER TABLE voice_cleanings ADD COLUMN preset_id TEXT NOT NULL DEFAULT ''
    """,
    # v27: AI Sound Director — per-scene sound plan (tracks, events, edits) and the last mix/QC result
    """
    CREATE TABLE IF NOT EXISTS movie_sound (
        project_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        seq INTEGER NOT NULL,
        plan TEXT NOT NULL DEFAULT '{}',
        result TEXT NOT NULL DEFAULT '{}',
        edited INTEGER NOT NULL DEFAULT 0,
        updated_at REAL NOT NULL,
        PRIMARY KEY (project_id, version, seq)
    )
    """,
    # v28: texts the owner corrected or approved (textlibrary.py) and the last quality check of a planned script
    """
    CREATE TABLE IF NOT EXISTS text_library (
        id TEXT PRIMARY KEY,
        lang TEXT NOT NULL DEFAULT 'km',
        kind TEXT NOT NULL DEFAULT 'script',
        category TEXT NOT NULL DEFAULT '',
        topic TEXT NOT NULL DEFAULT '',
        original TEXT NOT NULL DEFAULT '',
        final TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '',
        ref TEXT NOT NULL DEFAULT '',
        approved INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_text_library ON text_library(lang, approved, created_at);
    ALTER TABLE plan_items ADD COLUMN quality TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE plan_items ADD COLUMN ai_script TEXT NOT NULL DEFAULT ''
    """,
    # v29: Studio login, one-time owner bootstrap and hashed sessions
    """
    CREATE TABLE studio_users (
        id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE NOT NULL,
        email TEXT UNIQUE COLLATE NOCASE NOT NULL, full_name TEXT NOT NULL,
        lang TEXT NOT NULL, role TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
        password_hash TEXT NOT NULL, google_sub TEXT UNIQUE, reset_hash TEXT UNIQUE, reset_until REAL,
        created REAL NOT NULL
    );
    CREATE TABLE studio_sessions (
        digest TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES studio_users(id) ON DELETE CASCADE,
        expires REAL NOT NULL
    );
    CREATE INDEX studio_session_user ON studio_sessions(user_id);
    CREATE TABLE studio_logins (user_id INTEGER, happened REAL NOT NULL, success INTEGER NOT NULL, client TEXT NOT NULL);
    CREATE TABLE studio_setup (digest TEXT PRIMARY KEY, expires REAL NOT NULL)
    """,
    # v30: one license can activate exactly one account. Existing accounts are unchanged.
    """
    CREATE TABLE studio_licenses (
        id INTEGER PRIMARY KEY, digest TEXT UNIQUE NOT NULL, suffix TEXT NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('creator','viewer')),
        issuer INTEGER NOT NULL REFERENCES studio_users(id), issued REAL NOT NULL,
        user_id INTEGER UNIQUE REFERENCES studio_users(id), redeemed REAL, revoked REAL
    )
    """,
    # v31: renewable entitlements. Remove v30's UNIQUE(user_id) while retaining every key and its id.
    """
    ALTER TABLE studio_users ADD COLUMN trial_started REAL;
    ALTER TABLE studio_users ADD COLUMN trial_expires REAL;
    ALTER TABLE studio_users ADD COLUMN trial_used INTEGER NOT NULL DEFAULT 0 CHECK(trial_used IN (0,1));
    ALTER TABLE studio_users ADD COLUMN legacy_access INTEGER NOT NULL DEFAULT 0 CHECK(legacy_access IN (0,1));
    UPDATE studio_users SET legacy_access=1 WHERE role!='super_admin' AND NOT EXISTS(
        SELECT 1 FROM studio_licenses WHERE user_id=studio_users.id);
    ALTER TABLE studio_licenses RENAME TO studio_keys_v30;
    CREATE TABLE studio_licenses (
        id INTEGER PRIMARY KEY, digest TEXT UNIQUE NOT NULL, suffix TEXT NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('creator','viewer')),
        issuer INTEGER NOT NULL REFERENCES studio_users(id), issued REAL NOT NULL,
        user_id INTEGER REFERENCES studio_users(id), redeemed REAL, revoked REAL,
        duration TEXT NOT NULL CHECK(duration IN ('DAILY','WEEKLY','MONTHLY','YEARLY','LIFETIME')),
        units INTEGER NOT NULL DEFAULT 1 CHECK(units=1), effective REAL, expires REAL,
        note TEXT NOT NULL DEFAULT '', revoked_by INTEGER REFERENCES studio_users(id),
        CHECK((user_id IS NULL AND redeemed IS NULL AND effective IS NULL AND expires IS NULL) OR
              (user_id IS NOT NULL AND redeemed IS NOT NULL AND effective IS NOT NULL AND
               ((duration='LIFETIME' AND expires IS NULL) OR (duration!='LIFETIME' AND expires IS NOT NULL AND expires>effective))))
    );
    INSERT INTO studio_licenses(id,digest,suffix,role,issuer,issued,user_id,redeemed,revoked,duration,effective)
        SELECT id,digest,suffix,role,issuer,issued,user_id,redeemed,revoked,'LIFETIME',redeemed FROM studio_keys_v30;
    DROP TABLE studio_keys_v30;
    CREATE INDEX studio_key_by_user ON studio_licenses(user_id,effective);
    CREATE INDEX studio_trial_end ON studio_users(trial_expires);
    CREATE TABLE subscription_events (
        id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES studio_users(id),
        key_id INTEGER REFERENCES studio_licenses(id), actor INTEGER REFERENCES studio_users(id),
        event TEXT NOT NULL, happened REAL NOT NULL, effective REAL, expires REAL,
        unique_event TEXT UNIQUE NOT NULL, seen INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX subscription_feed ON subscription_events(user_id,id);
    CREATE TABLE subscription_requests (
        user_id INTEGER PRIMARY KEY REFERENCES studio_users(id), requested REAL NOT NULL
    );
    INSERT INTO subscription_events(user_id,key_id,actor,event,happened,effective,unique_event,seen)
        SELECT user_id,id,user_id,'ACTIVATED',redeemed,effective,'legacy:'||id,1 FROM studio_licenses WHERE user_id IS NOT NULL;
    INSERT INTO subscription_events(user_id,key_id,event,happened,unique_event,seen)
        SELECT user_id,id,'REVOKED_EVENT',revoked,'revoked:'||id,1 FROM studio_licenses WHERE revoked IS NOT NULL;
    ALTER TABLE jobs ADD COLUMN studio_user_id INTEGER REFERENCES studio_users(id);
    ALTER TABLE publish_jobs ADD COLUMN studio_user_id INTEGER REFERENCES studio_users(id);
    CREATE INDEX jobs_studio_user ON jobs(studio_user_id);
    CREATE INDEX publish_studio_user ON publish_jobs(studio_user_id)
    """,
    """
    CREATE TABLE dub_projects (
        id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES studio_users(id), title TEXT NOT NULL,
        revision INTEGER NOT NULL, updated REAL NOT NULL, document TEXT NOT NULL
    );
    CREATE INDEX dub_owner ON dub_projects(owner, updated);
    CREATE TABLE dub_checkpoints (
        project TEXT NOT NULL REFERENCES dub_projects(id), stage TEXT NOT NULL, digest TEXT NOT NULL,
        payload TEXT NOT NULL, updated REAL NOT NULL, PRIMARY KEY(project, stage, digest)
    );
    CREATE INDEX dub_job_history ON jobs(studio_user_id, kind, created_at)
    """,
    """
    CREATE TABLE dub_translations (
        project TEXT NOT NULL REFERENCES dub_projects(id), source_key TEXT NOT NULL, character TEXT NOT NULL,
        source TEXT NOT NULL, target TEXT NOT NULL, origin TEXT NOT NULL, updated REAL NOT NULL,
        PRIMARY KEY(project, source_key, character)
    );
    CREATE TABLE dub_takes (
        project TEXT NOT NULL REFERENCES dub_projects(id), cue TEXT NOT NULL, input TEXT NOT NULL,
        seconds REAL NOT NULL, speed REAL NOT NULL, problem TEXT NOT NULL, detail TEXT NOT NULL, job TEXT NOT NULL,
        updated REAL NOT NULL, PRIMARY KEY(project, cue)
    )
    """,
    """
    CREATE TABLE episode_plans (
        id TEXT PRIMARY KEY, owner INTEGER NOT NULL, asset TEXT NOT NULL, project TEXT, title TEXT NOT NULL,
        revision INTEGER NOT NULL, updated REAL NOT NULL, document TEXT NOT NULL, facts TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX episode_plan_owner ON episode_plans(owner, updated)
    """,
    """
    CREATE TABLE dub_reviews (
        project TEXT NOT NULL REFERENCES dub_projects(id), cue TEXT NOT NULL, input TEXT NOT NULL, verdict TEXT NOT NULL,
        note TEXT NOT NULL, updated REAL NOT NULL, PRIMARY KEY(project, cue)
    )
    """,
    """
    CREATE TABLE episode_schedules (
        plan TEXT PRIMARY KEY REFERENCES episode_plans(id) ON DELETE CASCADE, owner INTEGER NOT NULL, status TEXT NOT NULL,
        settings TEXT NOT NULL, state TEXT NOT NULL, lease REAL NOT NULL DEFAULT 0, updated REAL NOT NULL
    );
    CREATE TABLE gemini_requests (
        day TEXT NOT NULL, model TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0, closed_until REAL NOT NULL DEFAULT 0, PRIMARY KEY(day, model)
    );
    CREATE TABLE dub_voice_log (
        project TEXT NOT NULL REFERENCES dub_projects(id) ON DELETE CASCADE, character TEXT NOT NULL, preset TEXT NOT NULL, why TEXT NOT NULL,
        facts TEXT NOT NULL DEFAULT '{}', at REAL NOT NULL
    );
    CREATE INDEX dub_voice_log_project ON dub_voice_log(project, at)
    """,
    # Project permissions (assistant/permissions.py). Existing projects get no record: the owner confirms them once.
    """
    CREATE TABLE dub_permissions (
        id INTEGER PRIMARY KEY, project TEXT NOT NULL REFERENCES dub_projects(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK(kind IN ('media','cloud','speech')), asset TEXT NOT NULL, source TEXT NOT NULL, owner INTEGER NOT NULL,
        granted REAL NOT NULL, revoked REAL
    );
    CREATE UNIQUE INDEX dub_permission_active ON dub_permissions(project, kind) WHERE revoked IS NULL
    """,
]


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(
        path, timeout=30, isolation_level=None
    )  # autocommit; explicit BEGIN where needed
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def session(settings: Settings) -> Iterator[sqlite3.Connection]:
    conn = connect(settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def immediate(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Write transaction that takes the RESERVED lock up front (atomic claims)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def migrate(settings: Settings) -> int:
    with session(settings) as conn:
        # Studio, worker and Telegram may start together. Read the version
        # after taking the write lock so only one process applies each change.
        with immediate(conn):
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if 0 < version < 31 and len(MIGRATIONS) >= 31:
                # The reserved lock keeps all writers out. A separate reader can
                # safely copy WAL pages without backing up the open transaction.
                backup = settings.db_path.with_name(f"before-subscriptions-v31-{time.time_ns()}.sqlite")
                backup.touch(mode=0o600, exist_ok=False)
                dest = sqlite3.connect(backup)
                try:
                    with session(settings) as src:
                        src.backup(dest)
                    if dest.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise sqlite3.DatabaseError("Subscription backup failed verification")
                finally:
                    dest.close()
            for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
                for stmt in [s.strip() for s in sql.split(";") if s.strip()]:
                    conn.execute(stmt)
                conn.execute(f"PRAGMA user_version={i}")
                version = i
        _import_legacy(settings, conn)
        return version


def _import_legacy(settings: Settings, conn: sqlite3.Connection) -> None:
    """Copy jobs from the original MVP database (data/jobs.db) without modifying it."""
    legacy = settings.data_dir / "jobs.db"
    if not legacy.exists():
        return
    marker = settings.data_dir / ".legacy_imported"
    if marker.exists():
        return
    try:
        old = sqlite3.connect(legacy)
        rows = old.execute(
            "SELECT id, status, progress, message, outputs FROM jobs"
        ).fetchall()
        old.close()
    except sqlite3.Error:
        return
    now = time.time()
    with immediate(conn):
        for jid, status, progress, message, outputs in rows:
            status = status if status in ("done", "failed") else "failed"
            conn.execute(
                "INSERT OR IGNORE INTO jobs (id, kind, title, status, progress, message, outputs, created_at, updated_at, legacy_dir)"
                " VALUES (?, 'legacy', 'Imported MVP job', ?, ?, ?, ?, ?, ?, ?)",
                (
                    jid,
                    status,
                    progress or 0,
                    message or "",
                    outputs or "[]",
                    now,
                    now,
                    str(settings.data_dir / jid),
                ),
            )
    marker.write_text(json.dumps({"imported": len(rows), "at": now}))
