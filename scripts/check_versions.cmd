@echo off
setlocal

REM Run from Windows CMD at repo root:
REM   scripts\check_versions.cmd
REM Copy-paste the entire output into chat.

echo === Hackathon prereq check ===
echo Run date: %DATE% %TIME%
echo.

echo --- Windows ---
ver
echo.

echo --- WSL ---
wsl --version
echo.

echo --- Docker ---
docker --version
echo.

echo --- Docker Compose (should be v2) ---
docker compose version
echo.

echo --- Git ---
git --version
echo.

echo --- AWS CLI ---
aws --version
echo.

echo --- AWS identity (verifies your creds are configured) ---
aws sts get-caller-identity
echo.

echo --- Claude Code (runs inside WSL login shell for correct PATH) ---
wsl -- bash -lc "claude --version"
echo.

echo --- Host Python (optional, for editor IntelliSense) ---
python --version
echo.

echo --- Host Node.js (optional, for editor IntelliSense) ---
node --version
echo.

echo --- Host npm (comes with Node) ---
npm --version
echo.

echo === End of check ===

endlocal
