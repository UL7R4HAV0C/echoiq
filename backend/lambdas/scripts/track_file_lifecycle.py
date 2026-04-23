"""
File Lifecycle Tracker for Fraud Analytics Pipeline

Tracks a specific audio file through all pipeline stages.

PRIMARY PATH (L2b — Gemini direct transcription):
  1. Upload               (audio/ in S3)
  2. Gemini Transcription (L2b → transcriptions/ directly)
  3. Call Analysis        (L5 → call_analysis/) + Compliance (L6 → compliance/)  [parallel]
  4. Results API          (GET /results, /analysis, /compliance, /full)

FALLBACK PATH (L2b failure only — AWS Transcribe route):
  1. Upload               (audio/ in S3)
  2. AWS Transcribe       (L1 starts transcription job)
  3. Enhance & Save       (L2 → transcriptions/ for en-IN/hi-IN,
                               → transcriptions_regional/ for regional languages)
  4. Regional Analysis    (L7 → transcriptions/ — regional languages only)
  5. Call Analysis        (L5 → call_analysis/) + Compliance (L6 → compliance/)  [parallel]
  6. Results API          (GET /results, /analysis, /compliance, /full)

Both paths produce the same final output in transcriptions/ — the audio file is tagged
transcribed=true once transcription is complete (by either L2b or L2).

Usage:
    python track_file_lifecycle.py                              # Interactive mode
    python track_file_lifecycle.py <alert_id__filename.ext>    # Direct tracking
    python track_file_lifecycle.py <alert_id>                  # Auto-discover by alert_id
"""

import json
import re
import sys
from datetime import datetime, timedelta, timezone

import boto3
from botocore.exceptions import ClientError

# ─── Configuration ────────────────────────────────────────────────────────────
AWS_REGION = "ap-south-1"
S3_BUCKET = "cn-fraud-analysis"

LAMBDA_FUNCTIONS = {
    "upload":              "receive-and-upload-fraud-analysis",
    "gemini_transcription":"gemini-transcription-fraud-analysis",   # Primary path
    "transcription":       "start-transcription-fraud-analysis",    # Fallback only
    "enhance":             "enhance-and-save-fraud-analysis",       # Fallback only
    "regional":            "regional-analysis-fraud-analysis",      # Fallback regional only
    "analysis":            "call-analysis-fraud-analysis",
    "compliance":          "compliance-check-fraud-analysis",
    "results":             "get-results-fraud-analysis",
    "get_full":            "get-full-fraud-analysis",
    "get_list":            "get-list-fraud-analysis",
}

TRANSCRIBE_JOB_PREFIX = "fraud-analysis-"
SUPPORTED_EXTENSIONS = (".mp3", ".wav", ".mp4", ".m4a", ".flac")

# ─── AWS Clients ──────────────────────────────────────────────────────────────
s3 = boto3.client("s3", region_name=AWS_REGION)
transcribe = boto3.client("transcribe", region_name=AWS_REGION)
logs = boto3.client("logs", region_name=AWS_REGION)

# ─── Display helpers ──────────────────────────────────────────────────────────
RESET = "\033[0m"
BOLD = "\033[1m"
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
DIM = "\033[2m"
MAGENTA = "\033[95m"
WHITE = "\033[97m"

CHECK = f"{GREEN}\u2713{RESET}"
CROSS = f"{RED}\u2717{RESET}"
WARN = f"{YELLOW}\u26A0{RESET}"
ARROW = f"{CYAN}\u2192{RESET}"
ERROR_TAG = f"{RED}{BOLD}[ERROR]{RESET}"


def header(text):
    width = 80
    print(f"\n{BOLD}{CYAN}{'=' * width}{RESET}")
    print(f"{BOLD}{CYAN}  {text}{RESET}")
    print(f"{BOLD}{CYAN}{'=' * width}{RESET}")


def stage_header(num, title):
    print(f"\n{BOLD}{MAGENTA}Stage {num}: {title}{RESET}")
    print(f"{DIM}{'─' * 70}{RESET}")


def kv(key, value, indent=2):
    print(f"{' ' * indent}{BOLD}{key}:{RESET} {value}")


def success(msg):
    print(f"  {CHECK} {msg}")


def fail(msg):
    print(f"  {CROSS} {RED}{msg}{RESET}")


def warn(msg):
    print(f"  {WARN} {msg}")


def info(msg):
    print(f"  {ARROW} {msg}")


def error(msg):
    print(f"  {ERROR_TAG} {RED}{msg}{RESET}")


# ─── Input / Discovery ───────────────────────────────────────────────────────
def resolve_file_key(user_input):
    """
    Accepts any of:
      - alert_id__filename.ext        (full key)
      - alert_id                      (auto-discover from S3)
      - audio/alert_id__filename.ext  (strip prefix)
    Returns (file_key, alert_id, original_filename) or exits on failure.
    """
    user_input = user_input.strip().strip('"').strip("'")

    # Strip leading S3 prefixes if pasted
    for prefix in ("audio/", "transcriptions/", "transcriptions_regional/",
                   "call_analysis/", "compliance/"):
        if user_input.startswith(prefix):
            user_input = user_input[len(prefix):]
            break

    # Strip .json suffix if they pasted a JSON key
    if user_input.endswith(".json"):
        user_input = user_input[:-5]

    # Check if it looks like alert_id__filename.ext
    if "__" in user_input and "." in user_input.split("__", 1)[1]:
        file_key = user_input
        alert_id = file_key.split("__")[0]
        original_filename = file_key.split("__", 1)[1]
        return file_key, alert_id, original_filename

    # Otherwise treat as alert_id and search S3
    alert_id = user_input
    print(f"\n  {ARROW} Searching S3 for files with alert_id: {BOLD}{alert_id}{RESET}")
    matches = discover_files_by_alert_id(alert_id)

    if not matches:
        print(f"  {CROSS} No files found in audio/ with alert_id '{alert_id}'")
        print(f"  {ARROW} Trying transcriptions/ prefix...")
        matches = discover_files_by_alert_id(alert_id, prefix="transcriptions/")
        if matches:
            audio_matches = discover_files_by_alert_id(alert_id, prefix="audio/")
            if audio_matches:
                matches = audio_matches

    if not matches:
        print(f"  {CROSS} No files found anywhere for alert_id '{alert_id}'")
        return None, None, None

    if len(matches) == 1:
        key = matches[0]
        file_key = key.split("/")[-1]
        alert_id = file_key.split("__")[0]
        original_filename = file_key.split("__", 1)[1]
        print(f"  {CHECK} Found: {file_key}")
        return file_key, alert_id, original_filename

    # Multiple matches — let user pick
    print(f"\n  Found {len(matches)} files for alert_id '{alert_id}':\n")
    for idx, key in enumerate(matches, 1):
        name = key.split("/")[-1]
        print(f"    {BOLD}{idx}.{RESET} {name}")

    while True:
        try:
            choice = input(f"\n  Select file [1-{len(matches)}]: ").strip()
            idx = int(choice)
            if 1 <= idx <= len(matches):
                key = matches[idx - 1]
                file_key = key.split("/")[-1]
                alert_id = file_key.split("__")[0]
                original_filename = file_key.split("__", 1)[1]
                return file_key, alert_id, original_filename
        except (ValueError, IndexError):
            pass
        print(f"  {WARN} Invalid choice, try again")


def discover_files_by_alert_id(alert_id, prefix="audio/"):
    """List all S3 keys under a prefix that start with the given alert_id."""
    try:
        response = s3.list_objects_v2(
            Bucket=S3_BUCKET, Prefix=f"{prefix}{alert_id}", MaxKeys=20
        )
        return [obj["Key"] for obj in response.get("Contents", [])]
    except ClientError:
        return []


def list_recent_files(limit=15):
    """List the most recent audio files in S3 for interactive selection."""
    try:
        response = s3.list_objects_v2(
            Bucket=S3_BUCKET, Prefix="audio/", MaxKeys=1000
        )
        contents = response.get("Contents", [])
        if not contents:
            return []
        contents.sort(key=lambda x: x["LastModified"], reverse=True)
        return contents[:limit]
    except ClientError:
        return []


def interactive_menu():
    """Show interactive menu for file selection."""
    header("FILE LIFECYCLE TRACKER — Fraud Analytics Pipeline")
    print(f"  {BOLD}Bucket:{RESET}  {S3_BUCKET}")
    print(f"  {BOLD}Region:{RESET}  {AWS_REGION}")

    print(f"\n  {BOLD}How would you like to find the file?{RESET}\n")
    print(f"    {BOLD}1.{RESET} Enter filename     (alert_id__filename.ext)")
    print(f"    {BOLD}2.{RESET} Enter alert_id      (auto-discover files)")
    print(f"    {BOLD}3.{RESET} Browse recent files (pick from latest uploads)")
    print(f"    {BOLD}4.{RESET} Search by keyword   (partial filename match)")
    print(f"    {BOLD}0.{RESET} Exit")

    while True:
        try:
            choice = input(f"\n  {BOLD}Select option [0-4]:{RESET} ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\n")
            sys.exit(0)

        if choice == "0":
            print("\n  Bye!")
            sys.exit(0)

        elif choice == "1":
            try:
                filename = input("  Enter filename: ").strip()
            except (KeyboardInterrupt, EOFError):
                print("\n")
                sys.exit(0)
            if not filename:
                print(f"  {WARN} No filename entered")
                continue
            return resolve_file_key(filename)

        elif choice == "2":
            try:
                alert_id = input("  Enter alert_id: ").strip()
            except (KeyboardInterrupt, EOFError):
                print("\n")
                sys.exit(0)
            if not alert_id:
                print(f"  {WARN} No alert_id entered")
                continue
            return resolve_file_key(alert_id)

        elif choice == "3":
            return browse_recent_files()

        elif choice == "4":
            return search_by_keyword()

        else:
            print(f"  {WARN} Invalid option")


def browse_recent_files():
    """List recent audio uploads for selection."""
    print(f"\n  {ARROW} Fetching recent uploads...")
    files = list_recent_files(limit=20)

    if not files:
        print(f"  {CROSS} No audio files found in S3")
        return None, None, None

    print(f"\n  {BOLD}Recent uploads ({len(files)} files):{RESET}\n")
    print(f"    {'#':>3}  {'Filename':<60} {'Size':>8}  {'Uploaded'}")
    print(f"    {'─' * 3}  {'─' * 60} {'─' * 8}  {'─' * 20}")

    for idx, obj in enumerate(files, 1):
        name = obj["Key"].replace("audio/", "")
        size_kb = obj["Size"] / 1024
        modified = obj["LastModified"].strftime("%Y-%m-%d %H:%M")
        display_name = name[:58] + ".." if len(name) > 60 else name
        print(f"    {idx:>3}  {display_name:<60} {size_kb:>6.1f}KB  {modified}")

    while True:
        try:
            choice = input(f"\n  Select file [1-{len(files)}] (or 0 to go back): ").strip()
            idx = int(choice)
            if idx == 0:
                return interactive_menu()
            if 1 <= idx <= len(files):
                key = files[idx - 1]["Key"]
                file_key = key.replace("audio/", "")
                alert_id = file_key.split("__")[0]
                original_filename = file_key.split("__", 1)[1]
                return file_key, alert_id, original_filename
        except (ValueError, IndexError):
            pass
        except (KeyboardInterrupt, EOFError):
            print("\n")
            sys.exit(0)
        print(f"  {WARN} Invalid choice")


def search_by_keyword():
    """Search audio files by keyword."""
    try:
        keyword = input("  Enter search keyword: ").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print("\n")
        sys.exit(0)

    if not keyword:
        print(f"  {WARN} No keyword entered")
        return None, None, None

    print(f"\n  {ARROW} Searching for '{keyword}' in audio/ ...")

    try:
        paginator = s3.get_paginator("list_objects_v2")
        matches = []
        for page in paginator.paginate(Bucket=S3_BUCKET, Prefix="audio/"):
            for obj in page.get("Contents", []):
                name = obj["Key"].replace("audio/", "").lower()
                if keyword in name:
                    matches.append(obj)

        if not matches:
            print(f"  {CROSS} No files matching '{keyword}'")
            return None, None, None

        matches.sort(key=lambda x: x["LastModified"], reverse=True)
        matches = matches[:20]

        print(f"\n  {BOLD}Found {len(matches)} matching files:{RESET}\n")
        for idx, obj in enumerate(matches, 1):
            name = obj["Key"].replace("audio/", "")
            size_kb = obj["Size"] / 1024
            modified = obj["LastModified"].strftime("%Y-%m-%d %H:%M")
            display_name = name[:55] + "..." if len(name) > 58 else name
            print(f"    {idx:>3}  {display_name:<58} {size_kb:>6.1f}KB  {modified}")

        while True:
            try:
                choice = input(f"\n  Select file [1-{len(matches)}] (or 0 to go back): ").strip()
                idx = int(choice)
                if idx == 0:
                    return interactive_menu()
                if 1 <= idx <= len(matches):
                    key = matches[idx - 1]["Key"]
                    file_key = key.replace("audio/", "")
                    alert_id = file_key.split("__")[0]
                    original_filename = file_key.split("__", 1)[1]
                    return file_key, alert_id, original_filename
            except (ValueError, IndexError):
                pass
            except (KeyboardInterrupt, EOFError):
                print("\n")
                sys.exit(0)
            print(f"  {WARN} Invalid choice")

    except ClientError as e:
        print(f"  {CROSS} S3 error: {e.response['Error']['Code']}")
        return None, None, None


# ─── Stage 1: Check Audio Upload ─────────────────────────────────────────────
def check_audio_upload(audio_key):
    stage_header(1, "Audio Upload (S3)")
    kv("S3 Key", audio_key)

    try:
        response = s3.head_object(Bucket=S3_BUCKET, Key=audio_key)
        success("Audio file EXISTS in S3")
        kv("Size", f"{response['ContentLength']:,} bytes ({response['ContentLength'] / 1024:.1f} KB)")
        kv("Content Type", response.get("ContentType", "unknown"))
        kv("Last Modified", str(response["LastModified"]))

        # Check tags (transcribed=true means it was processed by enhance-and-save)
        try:
            tags_response = s3.get_object_tagging(Bucket=S3_BUCKET, Key=audio_key)
            tags = {t["Key"]: t["Value"] for t in tags_response.get("TagSet", [])}
            if tags:
                kv("Tags", json.dumps(tags))
                if tags.get("transcribed") == "true":
                    success("Audio tagged as PROCESSED (transcribed=true) — L2b primary or L2 fallback completed")
                else:
                    warn("Audio NOT tagged as processed yet — transcription pipeline has not completed")
            else:
                warn("No tags on audio file — transcription pipeline has not completed yet")
        except ClientError as e:
            warn(f"Could not read tags: {e.response['Error']['Code']}")

        return response["LastModified"]

    except ClientError as e:
        if e.response["Error"]["Code"] in ("404", "NoSuchKey"):
            fail("Audio file NOT FOUND in S3")
            error("File may not have been uploaded, or alert_id/filename is wrong")
        else:
            fail(f"S3 error: {e.response['Error']['Code']} — {e.response['Error']['Message']}")
        return None


# ─── Stage 2: Check Transcription Job ────────────────────────────────────────
def check_transcription(file_key, alert_id, upload_time=None):
    stage_header(2, "AWS Transcribe Job (L1: start-transcription) — Fallback Path only")
    info("This stage only applies if L2b Gemini primary path failed — check Stage 3 (transcript output) first")
    if upload_time:
        info(f"Filtering to jobs created after: {(upload_time - timedelta(hours=1)).strftime('%Y-%m-%d %H:%M UTC')} (1h before upload)")

    matched_jobs = []

    try:
        for status in ["COMPLETED", "FAILED", "IN_PROGRESS", "QUEUED"]:
            kwargs = {
                "Status": status,
                "JobNameContains": TRANSCRIBE_JOB_PREFIX,
                "MaxResults": 100,
            }

            while True:
                response = transcribe.list_transcription_jobs(**kwargs)

                for job_summary in response.get("TranscriptionJobSummaries", []):
                    job_name = job_summary["TranscriptionJobName"]
                    try:
                        job_detail = transcribe.get_transcription_job(
                            TranscriptionJobName=job_name
                        )["TranscriptionJob"]
                        media_uri = job_detail.get("Media", {}).get("MediaFileUri", "")
                        if file_key in media_uri:
                            matched_jobs.append(job_detail)
                    except ClientError:
                        pass

                next_token = response.get("NextToken")
                if next_token:
                    kwargs["NextToken"] = next_token
                else:
                    break

        # Filter to jobs created near the upload time
        if upload_time and matched_jobs:
            cutoff = upload_time - timedelta(hours=1)
            recent = [j for j in matched_jobs if j.get("CreationTime") and j["CreationTime"] >= cutoff]
            if not recent:
                warn(f"Transcription job(s) found but all predate this upload (oldest: {matched_jobs[0].get('CreationTime', '?')}) — these are from a previous run")
                info("No new Transcribe job → L2b Gemini primary path handled this upload")
                return None
            matched_jobs = recent

        if not matched_jobs:
            warn("No transcription job found (jobs may have expired after ~90 days)")
            info("Checking CloudWatch logs for transcription evidence...")
            search_cloudwatch_for_file(
                LAMBDA_FUNCTIONS["transcription"], file_key, "L1 start-transcription"
            )
            search_cloudwatch_for_file(
                LAMBDA_FUNCTIONS["enhance"], alert_id, "L2 enhance-and-save"
            )
            return None

        for job in matched_jobs:
            job_name = job["TranscriptionJobName"]
            job_status = job["TranscriptionJobStatus"]
            status_color = GREEN if job_status == "COMPLETED" else (
                RED if job_status == "FAILED" else YELLOW
            )

            success(f"Transcription job FOUND: {job_name}")
            kv("Status", f"{status_color}{job_status}{RESET}")
            kv("Media URI", job.get("Media", {}).get("MediaFileUri", "N/A"))
            kv("Creation Time", str(job.get("CreationTime", "N/A")))
            kv("Completion Time", str(job.get("CompletionTime", "N/A")))

            if job.get("Settings"):
                settings = job["Settings"]
                kv("Speaker Diarization", str(settings.get("ShowSpeakerLabels", False)))
                kv("Max Speakers", str(settings.get("MaxSpeakerLabels", "N/A")))

            if job.get("LanguageCodes"):
                langs = [
                    f"{lc['LanguageCode']} ({lc.get('DurationInSeconds', 0):.0f}s)"
                    for lc in job["LanguageCodes"]
                ]
                kv("Languages Detected", ", ".join(langs))
            elif job.get("LanguageCode"):
                kv("Language", job["LanguageCode"])

            if job_status == "COMPLETED":
                transcript_uri = job.get("Transcript", {}).get("TranscriptFileUri", "")
                if transcript_uri:
                    kv("Transcript URI", transcript_uri[:120] + ("..." if len(transcript_uri) > 120 else ""))

            if job_status == "FAILED":
                error(f"Transcription FAILED: {job.get('FailureReason', 'unknown reason')}")

        return matched_jobs[0] if matched_jobs else None

    except ClientError as e:
        fail(f"Error querying Transcribe: {e.response['Error']['Code']}")
        error(f"Details: {e.response['Error'].get('Message', '')}")
        search_cloudwatch_for_file(LAMBDA_FUNCTIONS["transcription"], file_key, "L1 start-transcription")
        return None


# ─── Stage 3: Check Enhance & Save Output ────────────────────────────────────
def check_enhance_and_save(transcription_key, regional_key):
    stage_header(3, "Transcript Output (L2b Primary → transcriptions/ | L2/L7 Fallback → transcriptions/)")

    # Check main transcription output
    main_found = False
    regional_found = False

    kv("Main transcription key", transcription_key)
    try:
        response = s3.get_object(Bucket=S3_BUCKET, Key=transcription_key)
        body = response["Body"].read().decode("utf-8")
        data = json.loads(body)

        success("Transcript JSON EXISTS in S3 (L2b primary or L2/L7 fallback)")
        kv("Size", f"{len(body):,} bytes")
        kv("Last Modified", str(response["LastModified"]))
        kv("Alert ID", data.get("alert_id", "N/A"))
        kv("File Name", data.get("file_name", "N/A"))
        kv("Language Code", data.get("language_code", "N/A"))
        kv("Total Duration", data.get("total_duration", "N/A"))
        kv("Speaker Count", str(data.get("speaker_count", "N/A")))
        kv("Segment Count", str(data.get("segment_count", "N/A")))

        comm_quality = data.get("communication_quality")
        if comm_quality:
            kv("Call Clarity", comm_quality.get("callClarity", "N/A"))
            kv("Background Voices", str(comm_quality.get("backgroundVoices", "N/A")))
            kv("Customer Stress", comm_quality.get("customerStress", "N/A"))
            kv("Response Latency Risk", comm_quality.get("responseLatencyRisk", "N/A"))
            suspicious = comm_quality.get("suspiciousAudioRisk", "N/A")
            suspicious_color = RED if suspicious == "high" else (YELLOW if suspicious == "low" else GREEN)
            kv("Suspicious Audio Risk", f"{suspicious_color}{suspicious}{RESET}")
            note = comm_quality.get("suspiciousAudioNote", "")
            if note and note != "null":
                kv("Suspicious Audio Note", note[:150])
        else:
            warn("No communication_quality (Gemini audio signals) — GEMINI_API_KEY may not be set")

        # Preview transcription segments
        segments = data.get("transcription", {}).get("segments", [])
        if segments:
            print(f"\n  {BOLD}Transcription Preview (first 3 segments):{RESET}")
            for seg in segments[:3]:
                speaker = seg.get("speaker", "?")
                text = seg.get("text", "")
                start = seg.get("start_time", "")
                end = seg.get("end_time", "")
                audio_flag = seg.get("audio_flag", "")
                flag_str = f" {YELLOW}[{audio_flag}]{RESET}" if audio_flag else ""
                print(f"    [{start}-{end}] {CYAN}{speaker}{RESET}: {text[:80]}{'...' if len(text) > 80 else ''}{flag_str}")

        main_found = True
        return data

    except ClientError as e:
        if e.response["Error"]["Code"] == "NoSuchKey":
            fail("Enhanced transcription JSON NOT FOUND at transcriptions/ path")
            info("Checking regional intermediate path...")
        else:
            fail(f"S3 error: {e.response['Error']['Code']} — {e.response['Error']['Message']}")
            error("Could not read enhanced transcription")

    # Check regional intermediate
    kv("Regional intermediate key", regional_key)
    try:
        response = s3.get_object(Bucket=S3_BUCKET, Key=regional_key)
        body = response["Body"].read().decode("utf-8")
        data = json.loads(body)

        warn("Found REGIONAL INTERMEDIATE (Fallback path: L2 saved to transcriptions_regional/ — L7 regional-analysis not yet done)")
        kv("Language Code", data.get("language_code", "N/A"))
        kv("Total Duration", data.get("total_duration", "N/A"))
        kv("Segment Count", str(data.get("segment_count", "N/A")))
        regional_found = True
        return data

    except ClientError as e:
        if e.response["Error"]["Code"] == "NoSuchKey":
            fail("Regional intermediate NOT FOUND either")
            error("Transcription not yet in S3 — check CloudWatch for L2b (primary) or L2 (fallback) errors")
            search_cloudwatch_for_file(LAMBDA_FUNCTIONS["gemini_transcription"], alert_id, "L2b gemini-transcription")
            search_cloudwatch_for_file(LAMBDA_FUNCTIONS["enhance"], "", "L2 enhance-and-save recent errors")
        else:
            fail(f"S3 error reading regional intermediate: {e.response['Error']['Code']}")

    return None


# ─── Stage 4: Check Call Analysis Output ──────────────────────────────────────
def check_analysis(analysis_key, alert_id=""):
    stage_header(4, "Call Analysis (L5: call-analysis)")
    kv("S3 Key", analysis_key)

    try:
        response = s3.get_object(Bucket=S3_BUCKET, Key=analysis_key)
        body = response["Body"].read().decode("utf-8")
        data = json.loads(body)

        success("Call Analysis JSON EXISTS in S3")
        kv("Size", f"{len(body):,} bytes")
        kv("Last Modified", str(response["LastModified"]))

        analysis = data.get("analysis", {})
        if analysis:
            if analysis.get("parse_error"):
                error("Analysis JSON had a parse error — Claude returned non-JSON output")
                kv("Raw Response (first 200 chars)", str(analysis.get("raw_response", ""))[:200])
            else:
                overview = analysis.get("overview", {})
                risk_assessment = overview.get("risk_assessment", {})
                risk_level = risk_assessment.get("risk_level", "N/A")
                risk_score = risk_assessment.get("risk_score", "N/A")
                risk_color = RED if str(risk_level).upper() in ("CRITICAL", "HIGH") else (
                    YELLOW if str(risk_level).upper() == "MEDIUM" else GREEN
                )
                kv("Risk Level", f"{risk_color}{risk_level}{RESET} (score: {risk_score})")

                intent = analysis.get("voice_analytics", {}).get("behavioral_analysis", {}).get("customer_intent", "N/A")
                kv("Customer Intent", intent)

                summary = str(overview.get("call_summary", "N/A"))
                kv("Summary", summary[:150] + ("..." if len(summary) > 150 else ""))

                red_flags = analysis.get("voice_analytics", {}).get("red_flags", [])
                if red_flags:
                    kv("Red Flags", f"{len(red_flags)} detected — " + red_flags[0][:100])
        else:
            warn("Analysis field is empty in JSON")

        return data

    except ClientError as e:
        if e.response["Error"]["Code"] == "NoSuchKey":
            fail("Call Analysis JSON NOT FOUND in S3")
            error("L5 (call-analysis) has not completed — transcription may not exist or L5 errored")
            search_cloudwatch_for_file(LAMBDA_FUNCTIONS["analysis"], alert_id, "L5 call-analysis recent errors")
        else:
            fail(f"S3 error: {e.response['Error']['Code']} — {e.response['Error']['Message']}")
        return None


# ─── Stage 5: Check Compliance Output ────────────────────────────────────────
def check_compliance(compliance_key, alert_id=""):
    stage_header(5, "Compliance Check (L6: compliance-check)")
    kv("S3 Key", compliance_key)

    try:
        response = s3.get_object(Bucket=S3_BUCKET, Key=compliance_key)
        body = response["Body"].read().decode("utf-8")
        data = json.loads(body)

        success("Compliance JSON EXISTS in S3")
        kv("Size", f"{len(body):,} bytes")
        kv("Last Modified", str(response["LastModified"]))

        compliance = data.get("compliance", {})
        if compliance:
            if compliance.get("parse_error"):
                error("Compliance JSON had a parse error — Claude returned non-JSON output")
                kv("Raw Response (first 200 chars)", str(compliance.get("raw_response", ""))[:200])
            else:
                score = compliance.get("overall_score")
                if score is not None:
                    score_color = GREEN if score >= 80 else (YELLOW if score >= 51 else RED)
                    kv("Overall Score", f"{score_color}{score}{RESET}")
                perf = compliance.get("analyst_performance", {})
                rating = perf.get("rating")
                if rating:
                    rating_color = GREEN if rating == "Excellent" else (YELLOW if rating == "Good" else RED)
                    kv("Analyst Rating", f"{rating_color}{rating}{RESET}")
                note = str(perf.get("performance_note", compliance.get("summary", "N/A")))
                kv("Analyst Note", note[:200] + ("..." if len(note) > 200 else ""))
        else:
            warn("Compliance field is empty in JSON")

        return data

    except ClientError as e:
        if e.response["Error"]["Code"] == "NoSuchKey":
            fail("Compliance JSON NOT FOUND in S3")
            error("L6 (compliance-check) has not completed — transcription may not exist or L6 errored")
            search_cloudwatch_for_file(LAMBDA_FUNCTIONS["compliance"], alert_id, "L6 compliance-check recent errors")
        else:
            fail(f"S3 error: {e.response['Error']['Code']} — {e.response['Error']['Message']}")
        return None


# ─── Stage 6: Check Results API Availability ─────────────────────────────────
def check_results_api(transcription_key, analysis_key, compliance_key, alert_id):
    stage_header(6, "Results API (L4: get-results | L9: get-full | L10: get-list)")

    kv("GET /results/{alert_id}",    "reads from transcriptions/ → transcript + audio URL")
    kv("GET /analysis/{alert_id}",   "reads from call_analysis/ → fraud analysis JSON")
    kv("GET /compliance/{alert_id}", "reads from compliance/ → compliance audit JSON")
    kv("GET /full/{alert_id}",       "reads metadata/ + transcriptions/ + call_analysis/ + compliance/ → merged JSON")

    transcription_available = False
    analysis_available = False
    compliance_available = False

    try:
        s3.head_object(Bucket=S3_BUCKET, Key=transcription_key)
        transcription_available = True
        success(f"Transcription available → GET /results/{alert_id}")
    except ClientError:
        fail(f"Transcription NOT available → GET /results/{alert_id}")

    try:
        s3.head_object(Bucket=S3_BUCKET, Key=analysis_key)
        analysis_available = True
        success(f"Analysis available → GET /analysis/{alert_id}")
    except ClientError:
        fail(f"Analysis NOT available → GET /analysis/{alert_id}")

    try:
        s3.head_object(Bucket=S3_BUCKET, Key=compliance_key)
        compliance_available = True
        success(f"Compliance available → GET /compliance/{alert_id}")
    except ClientError:
        fail(f"Compliance NOT available → GET /compliance/{alert_id}")

    if transcription_available and analysis_available and compliance_available:
        success(f"All data present → GET /full/{alert_id} will return complete merged response")
    else:
        warn(f"GET /full/{alert_id} — incomplete (requires transcription + analysis + compliance)")

    return {
        "transcription": transcription_available,
        "analysis": analysis_available,
        "compliance": compliance_available,
    }


# ─── CloudWatch Helpers ────────────────────────────────────────────────────────
def search_cloudwatch_for_file(function_name, search_term, label):
    """Search CloudWatch logs for a specific Lambda function and search term."""
    log_group = f"/aws/lambda/{function_name}"
    try:
        start_time = int((datetime.now(timezone.utc) - timedelta(days=30)).timestamp() * 1000)
        end_time = int(datetime.now(timezone.utc).timestamp() * 1000)
        noise_prefixes = ("START ", "END ", "REPORT ")
        kwargs = dict(logGroupName=log_group, startTime=start_time, endTime=end_time, limit=20)
        if search_term:
            kwargs["filterPattern"] = f'"{search_term}"'
        response = logs.filter_log_events(**kwargs)
        events = response.get("events", [])
        meaningful = [e for e in events if not any(e["message"].strip().startswith(p) for p in noise_prefixes)]
        if meaningful:
            info(f"CloudWatch ({label}): {len(meaningful)} entries")
            for event in meaningful[:5]:
                ts = datetime.fromtimestamp(event["timestamp"] / 1000, tz=timezone.utc)
                msg = event["message"].strip()
                is_error = any(w in msg.lower() for w in ("error", "failed", "exception", "traceback"))
                prefix = f"  {ERROR_TAG}" if is_error else f"    {DIM}{ts.strftime('%H:%M:%S')}{RESET}"
                print(f"{prefix} {msg[:130]}")
        else:
            info(f"CloudWatch ({label}): No entries found")
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code != "ResourceNotFoundException":
            info(f"CloudWatch ({label}): Could not access log group ({code})")


def _fetch_report_for_request(log_group, request_id, start_ts, end_ts):
    """Fetch the REPORT line for a specific RequestId to get duration/memory."""
    try:
        resp = logs.filter_log_events(
            logGroupName=log_group,
            startTime=start_ts,
            endTime=end_ts,
            filterPattern=f'"REPORT RequestId: {request_id}"',
            limit=5,
        )
        for e in resp.get("events", []):
            if e["message"].startswith("REPORT"):
                return e["message"].strip()
    except ClientError:
        pass
    return None


def _extract_request_id(message):
    """Extract RequestId from a log line if present."""
    for marker in ("RequestId: ", "RequestId:"):
        if marker in message:
            after = message.split(marker, 1)[1].strip()
            rid = after.split()[0].rstrip(".,;")
            if len(rid) == 36 and rid.count("-") == 4:
                return rid
    return None


def _parse_report(report_line):
    """Parse REPORT line into (duration_ms, billed_ms, memory_mb, max_memory_mb)."""
    import re
    d = re.search(r"Duration: ([\d.]+) ms", report_line)
    m = re.search(r"Max Memory Used: (\d+) MB", report_line)
    return (
        float(d.group(1)) if d else None,
        int(m.group(1)) if m else None,
    )


# ─── Lambda Invocation Timeline ───────────────────────────────────────────────
def deep_cloudwatch_scan(alert_id, original_filename, upload_time=None):
    """
    Show exactly which lambdas were triggered for this file, when, and what happened.
    Anchored to audio upload time so old jobs don't appear as current.
    """
    header("LAMBDA INVOCATION TIMELINE")

    base_name = original_filename.rsplit(".", 1)[0] if original_filename else alert_id
    search_terms = list(dict.fromkeys([alert_id, original_filename, base_name]))  # deduplicated

    # Anchor search window to upload time
    if upload_time:
        window_start = upload_time - timedelta(minutes=5)
        print(f"  Search window: {window_start.strftime('%Y-%m-%d %H:%M:%S UTC')} → now")
        print(f"  (5 min before audio upload at {upload_time.strftime('%H:%M:%S UTC')})")
    else:
        window_start = datetime.now(timezone.utc) - timedelta(hours=48)
        print("  Search window: last 48 hours (no upload time available)")

    start_ts = int(window_start.timestamp() * 1000)
    end_ts   = int(datetime.now(timezone.utc).timestamp() * 1000)

    print(f"  Search terms:  {', '.join(t for t in search_terms if t)}\n")

    noise_prefixes = ("START ", "END ", "INIT_START ")

    for stage_key, function_name in LAMBDA_FUNCTIONS.items():
        log_group = f"/aws/lambda/{function_name}"
        label = f"{BOLD}{function_name}{RESET}"

        # ── Search for this file across all search terms ──────────────────────
        matched_events = []
        matched_request_ids = set()
        search_error = None

        for term in search_terms:
            if not term:
                continue
            try:
                resp = logs.filter_log_events(
                    logGroupName=log_group,
                    startTime=start_ts,
                    endTime=end_ts,
                    filterPattern=f'"{term}"',
                    limit=50,
                )
                for e in resp.get("events", []):
                    matched_events.append(e)
                    rid = _extract_request_id(e["message"])
                    if rid:
                        matched_request_ids.add(rid)
            except ClientError as ex:
                code = ex.response["Error"]["Code"]
                if code == "ResourceNotFoundException":
                    search_error = "log group does not exist yet"
                else:
                    search_error = code
                break

        if search_error:
            print(f"  {DIM}{CROSS} {label}  —  {search_error}{RESET}\n")
            continue

        # ── Fetch REPORT lines for timing info ────────────────────────────────
        report_by_rid = {}
        for rid in matched_request_ids:
            report = _fetch_report_for_request(log_group, rid, start_ts, end_ts)
            if report:
                report_by_rid[rid] = report

        # ── Deduplicate and sort matched events ───────────────────────────────
        seen_keys = set()
        unique_events = []
        for e in sorted(matched_events, key=lambda x: x["timestamp"]):
            k = (e["logStreamName"], e["timestamp"], e["message"][:60])
            if k not in seen_keys:
                seen_keys.add(k)
                unique_events.append(e)

        meaningful = [e for e in unique_events if not any(e["message"].strip().startswith(p) for p in noise_prefixes)]

        if meaningful:
            # ── Triggered for this file ───────────────────────────────────────
            error_count = sum(
                1 for e in meaningful
                if any(w in e["message"].lower() for w in ("error", "failed", "exception", "traceback"))
            )
            status = f"{RED}{BOLD}TRIGGERED — {error_count} ERROR(S){RESET}" if error_count else f"{GREEN}{BOLD}TRIGGERED{RESET}"
            print(f"  {CHECK} {label}")
            print(f"      Status:  {status}")
            print(f"      Invocations for this file: {len(matched_request_ids)}")

            # Show timing from REPORT lines
            for rid, report in report_by_rid.items():
                dur, mem = _parse_report(report)
                parts = []
                if dur is not None:
                    parts.append(f"duration {dur/1000:.1f}s" if dur >= 1000 else f"duration {dur:.0f}ms")
                if mem is not None:
                    parts.append(f"memory {mem}MB")
                if parts:
                    print(f"      Timing:  {', '.join(parts)}  (RequestId: {rid[:8]}...)")

            # Show log lines
            print("      Log:")
            for e in meaningful[:10]:
                ts  = datetime.fromtimestamp(e["timestamp"] / 1000, tz=timezone.utc)
                msg = e["message"].strip()
                is_error = any(w in msg.lower() for w in ("error", "failed", "exception", "traceback"))
                display  = msg[:140] + ("..." if len(msg) > 140 else "")
                if is_error:
                    print(f"        {ts.strftime('%H:%M:%S')} {RED}{display}{RESET}")
                else:
                    print(f"        {DIM}{ts.strftime('%H:%M:%S')}{RESET} {display}")
            if len(meaningful) > 10:
                print(f"        {DIM}... and {len(meaningful) - 10} more entries{RESET}")

        else:
            # ── Not triggered for this file — check if invoked at all ─────────
            try:
                resp = logs.filter_log_events(
                    logGroupName=log_group,
                    startTime=start_ts,
                    endTime=end_ts,
                    filterPattern="START RequestId",
                    limit=20,
                )
                start_events = resp.get("events", [])
            except ClientError:
                start_events = []

            if start_events:
                print(f"  {WARN} {label}")
                print(f"      Status:  {YELLOW}NOT triggered for this file — but was invoked {len(start_events)}x for other files in this window{RESET}")
                for e in start_events[:3]:
                    ts  = datetime.fromtimestamp(e["timestamp"] / 1000, tz=timezone.utc)
                    rid = _extract_request_id(e["message"]) or "?"
                    print(f"        {DIM}{ts.strftime('%H:%M:%S')}{RESET}  RequestId: {rid[:8]}...")
            else:
                print(f"  {CROSS} {label}")
                print(f"      Status:  {DIM}NOT triggered — no invocations found in this window{RESET}")

        print()


# ─── Summary ──────────────────────────────────────────────────────────────────
def print_summary(results):
    header("LIFECYCLE SUMMARY")

    stages = [
        ("Upload (audio/)",                                          results.get("upload")),
        ("AWS Transcribe Job (L1 — Fallback path only)",             results.get("transcription")),
        ("Transcript Output (transcriptions/ — primary or fallback)", results.get("enhance")),
        ("Call Analysis (L5 → call_analysis/)",                      results.get("analysis")),
        ("Compliance Check (L6 → compliance/)",                      results.get("compliance")),
        ("Results API (L4/L9)",                                      results.get("results_api")),
    ]

    last_completed = 0
    for i, (name, data) in enumerate(stages):
        if data is not None:
            if i == 5 and isinstance(data, dict):
                if data.get("transcription") or data.get("analysis") or data.get("compliance"):
                    last_completed = i + 1
            else:
                last_completed = i + 1

    print(f"\n  {BOLD}Pipeline Progress:{RESET}\n")

    for i, (name, data) in enumerate(stages):
        if data is not None:
            if i == 5 and isinstance(data, dict):
                all_ok = data.get("transcription") and data.get("analysis") and data.get("compliance")
                any_ok = data.get("transcription") or data.get("analysis") or data.get("compliance")
                if all_ok:
                    icon, status = CHECK, f"{GREEN}ALL ENDPOINTS AVAILABLE{RESET}"
                elif any_ok:
                    icon, status = WARN, f"{YELLOW}PARTIAL (some endpoints missing){RESET}"
                else:
                    icon, status = CROSS, f"{RED}NO ENDPOINTS AVAILABLE{RESET}"
            else:
                icon, status = CHECK, f"{GREEN}COMPLETED{RESET}"
        else:
            icon, status = CROSS, f"{RED}NOT FOUND / PENDING{RESET}"

        print(f"  {icon} Stage {i + 1}: {name}")
        print(f"  {'|' if i < len(stages) - 1 else ' '}   Status: {status}")
        if i < len(stages) - 1:
            print("  |")

    print(f"\n  {'─' * 55}")
    if last_completed >= 6:
        print(f"  {GREEN}{BOLD}PIPELINE COMPLETE{RESET} — All stages finished")
    elif last_completed >= 4:
        print(f"  {CYAN}{BOLD}PIPELINE MOSTLY DONE{RESET} — Completed through stage {last_completed}")
    elif last_completed == 0:
        print(f"  {RED}{BOLD}PIPELINE NOT STARTED{RESET} — File not found in S3")
    else:
        print(f"  {YELLOW}{BOLD}PIPELINE IN PROGRESS{RESET} — Completed through stage {last_completed}")


# ─── Run Pipeline Tracker ────────────────────────────────────────────────────
def run_tracker(file_key, alert_id, original_filename):
    """Run full pipeline tracking for the given file."""
    base_name = original_filename.rsplit(".", 1)[0]
    audio_key             = f"audio/{file_key}"
    transcription_key     = f"transcriptions/{alert_id}__{base_name}.json"
    regional_key          = f"transcriptions_regional/{alert_id}__{base_name}.json"
    analysis_key          = f"call_analysis/{alert_id}__{base_name}.json"
    compliance_key        = f"compliance/{alert_id}__{base_name}.json"

    header("TRACKING FILE — Fraud Analytics Pipeline")
    print(f"  {BOLD}File:{RESET}       {file_key}")
    print(f"  {BOLD}Alert ID:{RESET}   {alert_id}")
    print(f"  {BOLD}Filename:{RESET}   {original_filename}")
    print(f"  {BOLD}Bucket:{RESET}     {S3_BUCKET}")
    print(f"  {BOLD}Region:{RESET}     {AWS_REGION}")
    print(f"  {BOLD}Time:{RESET}       {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}")
    print(f"\n  {BOLD}Expected S3 Keys:{RESET}")
    print(f"    audio/                   {audio_key}")
    print(f"    transcriptions/          {transcription_key}  (primary: L2b | fallback: L2 or L7)")
    print(f"    transcriptions_regional/ {regional_key}  (fallback regional only)")
    print(f"    call_analysis/           {analysis_key}")
    print(f"    compliance/              {compliance_key}")

    results = {}

    upload_time = check_audio_upload(audio_key)           # returns LastModified datetime or None
    results["upload"]       = upload_time
    results["transcription"]= check_transcription(file_key, alert_id, upload_time)
    results["enhance"]      = check_enhance_and_save(transcription_key, regional_key)
    results["analysis"]     = check_analysis(analysis_key, alert_id)
    results["compliance"]   = check_compliance(compliance_key, alert_id)
    results["results_api"]  = check_results_api(
        transcription_key, analysis_key, compliance_key, alert_id
    )

    deep_cloudwatch_scan(alert_id, original_filename, upload_time)
    print_summary(results)
    print()


# ─── Main ─────────────────────────────────────────────────────────────────────
def main():
    if len(sys.argv) > 1:
        user_input = " ".join(sys.argv[1:])
        file_key, alert_id, original_filename = resolve_file_key(user_input)
        if file_key is None:
            sys.exit(1)
        run_tracker(file_key, alert_id, original_filename)
        return

    # Interactive loop
    while True:
        file_key, alert_id, original_filename = interactive_menu()

        if file_key is None:
            continue

        run_tracker(file_key, alert_id, original_filename)

        print(f"\n{BOLD}{'─' * 80}{RESET}")
        try:
            again = input("\n  Track another file? [y/N]: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\n")
            break
        if again not in ("y", "yes"):
            print("\n  Bye!")
            break


if __name__ == "__main__":
    main()
