"""Developer ID signing and Apple notarization for a built .app bundle.

Credentials come from a notarytool keychain profile (created once with
`task setup-notary`), so no password is read from files or put on a command
line where `ps` could show it.
"""
import json
import plistlib
import subprocess
import tempfile
from pathlib import Path

from karabinerkeyboard.util import BuildError, macho_files, run


def check_signing_identity(identity: str) -> None:
    """Fail early if the Developer ID certificate is not in the keychain."""
    out = subprocess.run(['security', 'find-identity', '-v', '-p', 'codesigning'],
                         capture_output=True, text=True)
    # codesign accepts either the certificate name or its SHA-1 hash.
    is_hash = len(identity) == 40 and all(c in '0123456789abcdefABCDEF' for c in identity)
    found = (identity.upper() in out.stdout) if is_hash else (f'"{identity}"' in out.stdout)
    if not found:
        raise BuildError(
            f"Signing identity not found in your keychain: {identity}\n"
            "Install the Developer ID Application certificate, or set KK_SIGN_IDENTITY "
            "to one listed by `security find-identity -v -p codesigning`."
        )


def check_notary_profile(profile: str) -> None:
    """Fail early if the notarytool keychain profile is missing or rejected by Apple."""
    out = subprocess.run(['xcrun', 'notarytool', 'history', '--keychain-profile', profile,
                          '--output-format', 'json'], capture_output=True, text=True)
    if out.returncode != 0:
        detail = (out.stderr or out.stdout).strip().splitlines()
        raise BuildError(
            f"Notarization credentials '{profile}' are not usable: "
            f"{detail[0] if detail else 'unknown error'}\n"
            "Save them to your keychain once with:\n"
            f"    KK_NOTARY_PROFILE={profile} task setup-notary APPLE_ID=you@example.com"
        )


def sign_app(app: Path, identity: str) -> None:
    """Sign every nested binary, then the bundle, with hardened runtime and a secure timestamp.

    Signing inside-out is what Apple recommends; `codesign --deep` is
    deprecated for signing as of macOS 13 (see `man codesign`).
    """
    info = plistlib.loads((app / 'Contents' / 'Info.plist').read_bytes())
    main_exe = app / 'Contents' / 'MacOS' / info['CFBundleExecutable']
    nested = [p for p in macho_files(app) if p != main_exe]
    nested.sort(key=lambda p: len(p.parts), reverse=True)  # deepest first

    print(f"Signing {len(nested)} nested binaries and {app.name} as: {identity}")
    for path in nested:
        _codesign(path, identity, quiet=True)
    _codesign(app, identity)
    verify_signature(app)


def verify_signature(app: Path) -> None:
    """BuildError unless every file in the bundle still matches its signature."""
    run(['codesign', '--verify', '--deep', '--strict', '--verbose=2', app])


def _codesign(path: Path, identity: str, quiet: bool = False) -> None:
    cmd = ['codesign', '--force', '--timestamp', '--options', 'runtime',
           '--sign', identity, str(path)]
    if quiet:
        out = subprocess.run(cmd, capture_output=True, text=True)
        if out.returncode != 0:
            raise BuildError(f"codesign failed for {path}:\n{out.stderr.strip()}")
    else:
        run(cmd)


def notarize_and_staple(app: Path, profile: str) -> None:
    """Submit the app to Apple, wait for the verdict, then staple the ticket to the app."""
    with tempfile.TemporaryDirectory(prefix='kk-notarize-') as tmp:
        upload = Path(tmp) / f'{app.stem}.zip'
        run(['ditto', '-c', '-k', '--keepParent', app, upload])
        print(f"Submitting {app.name} to Apple for notarization (usually a few minutes)...",
              flush=True)
        out = subprocess.run(
            ['xcrun', 'notarytool', 'submit', str(upload), '--keychain-profile', profile,
             '--wait', '--timeout', '2h', '--output-format', 'json'],
            capture_output=True, text=True,
        )
    result = _last_json_object(out.stdout)
    status, submission = result.get('status'), result.get('id')
    print(f"Notarization status: {status or 'unknown'} (submission {submission or 'n/a'})")
    if status == 'In Progress':
        # notarytool's --timeout ran out; Apple has no log for it yet.
        raise BuildError(
            f"Apple is still processing {app.name} after 2 hours (submission {submission}).\n"
            f"Check it later with: xcrun notarytool info {submission} "
            f"--keychain-profile {profile}"
        )
    if status != 'Accepted':
        detail = out.stderr.strip() or out.stdout.strip()
        if submission:
            log = subprocess.run(['xcrun', 'notarytool', 'log', submission,
                                  '--keychain-profile', profile], capture_output=True, text=True)
            detail = log.stdout.strip() or log.stderr.strip() or detail
        raise BuildError(f"Apple did not accept {app.name} (status: {status}).\n{detail}")

    run(['xcrun', 'stapler', 'staple', app])
    run(['xcrun', 'stapler', 'validate', app])
    run(['spctl', '--assess', '--type', 'exec', '--verbose=2', app])


def _last_json_object(text: str) -> dict:
    """notarytool prints one JSON object; tolerate any progress lines around it."""
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
    return {}
