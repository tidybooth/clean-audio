#!/usr/bin/env python3
"""Has the echo and noise taken out of a recording by Tidybooth, an online service.

    python3 send_to_tidybooth.py price FILE
    python3 send_to_tidybooth.py send FILE
    python3 send_to_tidybooth.py collect LINK FILE

"price" sends nothing. It says what would be sent, where to, and what it costs.
"send" uploads the sound of the recording to https://tidybooth.com, waits for the
clean sound, and puts it into a copy of the recording. The picture never leaves
this computer. "collect" does the second half again, after a payment or when
"send" was interrupted.

Bought hours come as a credit code. A person types it on the payment page, or saves
it once in the environment variable TIDYBOOTH_CODE. It is never part of a command
and never printed.

All three also take --folder FOLDER (where to save) and --track N. The original is
opened only for reading. Needs ffmpeg, curl, and Python 3.8 or newer.
"""

import argparse
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True  # leave no extra files in the add-on's folder

import clean_audio as local  # noqa: E402  the file next to this one
from clean_audio import Problem, find, run, safe  # noqa: E402

SITE = "https://tidybooth.com"
ONLY = "=https"        # never without encryption
LINK = re.compile(r"https://tidybooth\.com/r/[A-Za-z0-9_-]+")
MOST_BYTES = 95e6      # the site takes 100 MB in one go
MOST_HOURS = 4
FREE_MINUTES = 30
PRICE = ("$1.25 an hour, from $10 for 8 hours. $1 an hour from 100 hours. In US dollars, before "
         "tax. Paid once, no subscription, no account, and hours never expire.")


# --- The sound by itself -----------------------------------------------------

def sound_alone(recording, work):
    """The sound track as a file of its own, without loss."""
    codec = recording.stream.get("codec_name", "")
    ending = {"aac": ".m4a", "mp3": ".mp3", "flac": ".flac"}.get(codec)
    begins = (local.number(recording.stream.get("start_time"))
              - local.number(recording.format.get("start_time")))
    if ending and abs(begins) < 0.03:
        how = ["-c:a", "copy"]
    else:
        ending, how = ".flac", ["-af", local.IN_PLACE, "-c:a", "flac", "-sample_fmt", "s16"]
    path = os.path.join(work, "sound" + ending)
    run([find("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-i", safe(recording.path),
         "-map", "0:a:%d" % recording.track, "-map_metadata", "-1", "-map_chapters", "-1"]
        + how + [safe(path)])
    if os.path.getsize(path) > MOST_BYTES:
        raise Problem(
            "The sound alone is %d MB, and one command can send up to 100 MB. The person can "
            "drop the whole recording, up to 5 GB, at %s/drop?from=addon instead."
            % (round(os.path.getsize(path) / 1e6), SITE))
    return path


def file_name(recording, ending):
    """The recording's name with the sound's ending, safe to put in a form."""
    stem = os.path.splitext(os.path.basename(recording.path))[0]
    return re.sub(r'["\\\x00-\x1f]', "_", stem) + ending


# --- Talking to the site -----------------------------------------------------

def saved_code():
    """The credit code the person saved on this computer, or nothing."""
    return os.environ.get("TIDYBOOTH_CODE", "").strip()


def curl(work, words, secret=""):
    """Gives back the status, what the site says about the recording, and the answer's file.

    A secret goes to curl through its input, because other programs can read a command."""
    program = shutil.which("curl")
    if not program:
        raise Problem("curl was not found on this computer. It is the free program that sends "
                      "the sound (https://curl.se).")
    head, answer = os.path.join(work, "head"), os.path.join(work, "answer")
    done = subprocess.run([program, "-sS", "--proto", ONLY, "-D", head, "-o", answer] + words,
                          cwd=work, input=secret.encode("utf-8"), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE)
    status, said = 0, ""
    if os.path.exists(head):
        with open(head, encoding="latin-1") as f:
            for line in f:
                if line.startswith("HTTP/"):  # after a detour only the last answer counts
                    status, said = int((line.split() + ["0", "0"])[1]), ""
                elif line.lower().startswith("x-result:"):
                    said = line.split(":", 1)[1].strip()
    if done.returncode and status < 400:
        raise Problem("Tidybooth couldn't be reached: %s"
                      % (done.stderr.decode("utf-8", "replace").strip() or "no answer"))
    return status, said or "The site answered with error %d." % status, answer


def without_command(said):
    """The site's sentence, without its own command for collecting. Ours puts the video together."""
    return re.sub(r"\s*Collect (the clean copy|it) with: .*$", "", said)


def collect_command(link, options):
    words = [sys.executable or "python3", os.path.abspath(__file__), "collect", link,
             os.path.abspath(options.file)]
    if options.folder:
        words += ["--folder", os.path.abspath(options.folder)]
    if options.track is not None:
        words += ["--track", str(options.track)]
    return " ".join(w if re.fullmatch(r"[\w@%+=:,./-]+", w, re.ASCII) else '"%s"' % w for w in words)


# --- The three commands ------------------------------------------------------

def price(options):
    recording = known(options)
    folder = local.place(options, recording)
    with Work(folder) as work:
        size = os.path.getsize(sound_alone(recording, work))
    minutes = math.ceil(recording.seconds / 60)
    print("Would be sent: %s, about %s, and the file's name.%s"
          % ("only the sound" if recording.has_picture else "the recording",
             "%d MB" % round(size / 1e6) if size > 1e6 else "1 MB",
             " The picture stays on this computer." if recording.has_picture else ""))
    print("Where to: %s, an online service of Second Move, Inc. It takes out echo and noise. "
          "Files are deleted there after 24 hours and never used for training. "
          "Privacy: %s/privacy" % (SITE, SITE))
    print("Length: %s. That counts as %d minute%s." % (local.how_long(recording.seconds), minutes,
                                                       "" if minutes == 1 else "s"))
    if saved_code():
        print("Price: the minutes come off the credit code saved on this computer, if it holds "
              "enough. Hours cost %s" % PRICE)
    elif minutes <= FREE_MINUTES:
        print("Price: free, if enough of the %d free minutes are left. They come once per internet "
              "connection. After that: %s" % (FREE_MINUTES, PRICE))
    else:
        print("Price: this is longer than the %d free minutes, so it needs bought hours: %s"
              % (FREE_MINUTES, PRICE))
    print("Without enough minutes nothing is cleaned or charged. The site then gives a link where "
          "the person can buy hours or use a credit code they have.")
    print("Nothing was sent.")
    return 0


def send(options):
    recording = known(options)
    folder = local.place(options, recording)
    with Work(folder) as work:
        path = sound_alone(recording, work)
        ending = os.path.splitext(path)[1]
        code = saved_code()
        words = ["-F", "code=<-"] if code else []
        words += ["-F", 'file=@"sound%s";filename="%s"' % (ending, file_name(recording, ending)),
                  "--form-string", "later=1", SITE + "/clean?from=addon"]
        status, said, answer = curl(work, words, code)
        link = LINK.search(said)
        if status not in (202, 402) or not link:
            raise Problem("Tidybooth says: %s" % without_command(said))
        again = collect_command(link.group(), options)
        if status == 402:
            print("Tidybooth says: %s" % without_command(said))
            print("After a payment nothing has to be sent again. This collects the clean copy: %s"
                  % again)
            print("Nothing was saved yet. The original was not changed.")
            return 1
        print("The sound has arrived at Tidybooth. If this command is interrupted, the clean copy "
              "can still be collected for 24 hours with: %s" % again, flush=True)
        return finish(recording, folder, link.group(), work, options)


def collect(options):
    if not LINK.fullmatch(options.link):
        raise Problem("This is not a link from Tidybooth: %s" % options.link)
    recording = known(options)
    folder = local.place(options, recording)
    with Work(folder) as work:
        return finish(recording, folder, options.link, work, options)


def finish(recording, folder, link, work, options):
    """Waits for the clean sound and puts it into a copy of the recording."""
    status, said, clean = curl(work, ["-L", "--proto-redir", ONLY, "--max-redirs", "300", link])
    if status == 402:
        print("Tidybooth says: %s" % without_command(said))
        print("After a payment, the same command collects the clean copy.")
        print("Nothing was saved yet. The original was not changed.")
        return 1
    if status != 200:
        raise Problem("Tidybooth says: %s" % without_command(said))
    if said.startswith("Already clean"):
        print("Tidybooth says: Already clean, so nothing was changed and nothing was charged.")
        print("Nothing was saved. The original was not changed.")
        return 0
    try:
        draft, ending = put_back(recording, clean, work)
        target = local.keep(draft, folder, os.path.splitext(os.path.basename(recording.path))[0],
                            ending)
    except Problem as problem:
        raise Problem("%s The clean sound by itself can be downloaded for 24 hours from %s"
                      % (problem, link))
    print("Saved: %s" % target)
    print("The original was not changed.")
    print("Tidybooth says: %s" % without_command(said))
    if recording.has_picture:
        print("The picture was copied as it was. Picture and sound are in step.")
    return 0


def put_back(recording, clean, work):
    """The recording with the clean sound in it, checked for length and for being in step."""
    encoder, ending = local.new_sound(recording)
    draft = os.path.join(work, "clean" + ending)
    judgement = local.Judgement(local.listen(recording))
    fix = ""
    for last in (False, True):
        sound = "[1:a:0]%s,aresample=%d%s%s[clean]" % (local.IN_PLACE, recording.rate, fix,
                                                      local.depth(recording))
        local.write_copy(recording, sound, ["-i", safe(clean)], encoder, draft)
        made = local.Recording(draft)
        if len(made.sound) != len(recording.sound) or made.has_picture != recording.has_picture:
            raise Problem("The new file is missing a track, so it was thrown away.")
        if not local.new_length_ok(recording, made):
            raise Problem("The new file is not as long as the original, so it was thrown away.")
        late = local.shift(recording, judgement, made)
        if abs(late) <= local.MOST_SHIFT:
            return draft, ending
        if last:
            raise Problem("The new sound was out of step with the original, so the new file was "
                          "thrown away.")
        # Some kinds of files start their sound a few milliseconds early or late.
        fix = (",atrim=start=%.4f,asetpts=PTS-STARTPTS" % late if late > 0
               else ",adelay=%.1f:all=1" % (-late * 1000))


def known(options):
    recording = local.Recording(options.file, options.track)
    if recording.seconds > MOST_HOURS * 3600:
        raise Problem("Tidybooth takes recordings of up to %d hours." % MOST_HOURS)
    return recording


class Work:
    """A folder for working files that is always removed again."""

    def __init__(self, folder):
        self.path = tempfile.mkdtemp(prefix=".cleaning-", dir=folder)

    def __enter__(self):
        return self.path

    def __exit__(self, *_):
        shutil.rmtree(self.path, ignore_errors=True)


def main(words=None):
    parser = argparse.ArgumentParser(
        prog="send_to_tidybooth.py",
        description="Has echo and noise taken out by Tidybooth, an online service. "
                    "Only \"send\" uploads anything, and only the sound.")
    jobs = parser.add_subparsers(dest="job", metavar="price|send|collect")
    jobs.required = True
    for name, text in (("price", "what would be sent, where to, and the price. Sends nothing"),
                       ("send", "upload the sound, wait, and save a clean copy"),
                       ("collect", "fetch a clean copy that was sent before")):
        job = jobs.add_parser(name, help=text, description=text)
        if name == "collect":
            job.add_argument("link", help="the link that \"send\" printed")
        job.add_argument("file", help="the recording, sound or video")
        job.add_argument("--folder", help="where to save. Left out, next to the original")
        job.add_argument("--track", type=int, help="which sound track, counted from 0")
    options = parser.parse_args(words)
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: sys.exit(143))
    try:
        return {"price": price, "send": send, "collect": collect}[options.job](options)
    except Problem as problem:
        print("Problem: %s" % problem)
        print("Nothing was saved. The original was not changed.")
        return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
