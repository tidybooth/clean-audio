#!/usr/bin/env python3
"""Check and clean the sound of a recording of someone talking.

    python3 clean_audio.py check FILE
    python3 clean_audio.py clean FILE [--strength light|normal|strong]
                                      [--folder FOLDER] [--track N]
                                      [--deep-filter PROGRAM]

Everything runs on this computer, with the ffmpeg and ffprobe programs that are
already installed. The script opens no network connection, installs nothing, and
opens the original only for reading. "clean" writes one new file, never over an
existing one. Needs Python 3.8 or newer and no extra packages.
"""

import argparse
import array
import cmath
import json
import math
import operator
import os
import shutil
import signal
import subprocess
import sys
import tempfile

# --- What counts as noise and echo -----------------------------------------

# How much louder the voice is than the quiet moments, in dB.
LITTLE_NOISE = 32
SOME_NOISE = 20
# Below this there is no clear talking to tell apart from the background.
NO_VOICE = 8

# How far the sound falls within 50 ms where the talking stops most suddenly.
# In a dry room it drops away. In a room with echo it hangs on. (Room acoustics
# calls the same idea "clarity", C50.)
LITTLE_ECHO = 18
SOME_ECHO = 12

# --- How the cleaning works --------------------------------------------------

STRENGTH = {"light": 6, "normal": 12, "strong": 20}  # dB of noise reduction
ABOVE_NOISE = 3          # the filter is told the noise is this much louder than measured
LEAST_GAIN = 3           # dB. A smaller improvement is not worth a new file
SMALL_GAIN = 6           # dB. Below this the person is told not to expect much
MOST_VOICE_CHANGE = 1.5  # dB. A bigger change means the voice was hurt
MOST_SHIFT = 0.004       # seconds the sound may move against the picture
MOST_SHIFT_ALONE = 0.06  # the same without a picture. Some old formats add a few ms

FRAME = 0.01             # seconds
RATE = 16000
BANDS = 4                # the voice as a whole, then three parts of it
SILENT = -85.0           # dB. Quieter than this is an empty stretch, not a room


class Problem(Exception):
    """Something the person needs to hear about. Nothing was saved."""


# --- Running ffmpeg ----------------------------------------------------------

def find(name):
    """The program's path. Desktop apps often start without the usual folders."""
    found = shutil.which(name)
    if found:
        return found
    for folder in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/snap/bin"):
        path = os.path.join(folder, name)
        if os.access(path, os.X_OK):
            return path
    raise Problem(
        "%s was not found on this computer. It is free and comes with ffmpeg "
        "(https://ffmpeg.org/download.html)." % name)


def safe(path):
    """A name that ffmpeg can't mistake for an option or a web address."""
    return "file:" + os.path.abspath(path)


def run(command):
    done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE)
    if done.returncode:
        lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Problem("%s stopped with an error: %s"
                      % (os.path.basename(command[0]), " / ".join(lines[-3:]) or "no message"))
    return done.stdout


# Fills gaps with silence and starts at zero, so that every moment keeps its place.
IN_PLACE = "aresample=async=1:first_pts=0"


def decode(path, track, graph, start, length):
    """Sound as numbers. `graph` is an ffmpeg filter chain that ends in [out]."""
    data = run([find("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error",
                "-ss", "%.3f" % start, "-t", "%.3f" % length, "-i", safe(path),
                "-filter_complex", "[0:a:%d]%s,%s" % (track, IN_PLACE, graph),
                "-map", "[out]", "-f", "f32le", "-"])
    numbers = array.array("f")
    numbers.frombytes(data[:len(data) // 4 * 4])
    if sys.byteorder == "big":
        numbers.byteswap()
    return numbers


# --- What is in the file -----------------------------------------------------

def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


class Recording:
    def __init__(self, path, track=None):
        if not os.path.isfile(path):
            raise Problem("There is no file at %s." % path)
        self.path = os.path.abspath(path)
        found = json.loads(run([
            find("ffprobe"), "-v", "error", "-show_format", "-show_streams",
            "-of", "json", safe(path)]).decode("utf-8", "replace") or "{}")
        self.streams = found.get("streams", [])
        self.format = found.get("format", {})
        self.sound = [s for s in self.streams if s.get("codec_type") == "audio"]
        if not self.sound:
            raise Problem("This file has no sound in it.")
        if track is None:
            marked = [i for i, s in enumerate(self.sound)
                      if s.get("disposition", {}).get("default")]
            track = marked[0] if marked else 0
        if not 0 <= track < len(self.sound):
            raise Problem("This file has %d sound track(s), counted from 0." % len(self.sound))
        self.track = track
        self.stream = self.sound[track]
        self.rate = int(number(self.stream.get("sample_rate"))) or 48000
        self.channels = int(number(self.stream.get("channels"))) or 1
        self.seconds = number(self.format.get("duration")) or number(self.stream.get("duration"))
        self.has_picture = any(
            s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
            for s in self.streams)
        if self.seconds <= 0:
            raise Problem("The length of this file can't be read.")

    def picture_start(self):
        """Seconds from the start of the file to its first picture."""
        for s in self.streams:
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic"):
                return number(s.get("start_time")) - number(self.format.get("start_time"))
        return 0.0

    def pieces(self):
        """Start and length: all of a short recording, or five minutes out of a long one."""
        if self.seconds <= 300:
            count = max(1, round(self.seconds / 60))
            return [(self.seconds / count * i, self.seconds / count) for i in range(count)]
        step = self.seconds / 5
        return [(step * (i + 0.5) - 30, 60.0) for i in range(5)]


# --- Listening ---------------------------------------------------------------

def db(power):
    return 10 * math.log10(power + 1e-12)


def percentile(values, share):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


def smooth(powers, width):
    """Running average of `width` frames, centred."""
    total, sums = 0.0, [0.0]
    for p in powers:
        total += p
        sums.append(total)
    half, count, out = width // 2, len(powers), []
    for i in range(count):
        a, b = max(0, i - half), min(count, i - half + width)
        out.append((sums[b] - sums[a]) / (b - a))
    return out


SPLIT = (
    "aresample=%d,aformat=sample_fmts=fltp:channel_layouts=mono,asplit=4[a][b][c][d];"
    "[a]highpass=f=100[v];[b]highpass=f=500,lowpass=f=1000[l];"
    "[c]highpass=f=1000,lowpass=f=2000[m];[d]highpass=f=2000,lowpass=f=4000[h];"
    "[v][l][m][h]amerge=inputs=4[out]" % RATE)


def powers_of(numbers):
    """The power of each band in every 10 ms, from four interleaved bands."""
    hop = int(RATE * FRAME)
    count = len(numbers) // (hop * BANDS)
    bands = []
    for band in range(BANDS):
        one = numbers[band::BANDS]
        bands.append([sum(map(operator.mul, part, part)) / hop
                      for part in (one[i * hop:(i + 1) * hop] for i in range(count))])
    return bands


def listen(recording, path=None, track=None):
    """The power of each band over time, one entry for each piece."""
    return [powers_of(decode(path or recording.path,
                             recording.track if track is None else track,
                             SPLIT, start, length))
            for start, length in recording.pieces()]


def background(heard):
    """How loud the background is: the level of the quietest moments."""
    quiet, above = percentile(heard, 0.05), percentile(heard, 0.1)
    if above - quiet < 3:
        return quiet  # a floor that stays put is the background
    # Hardly any pauses. Most quiet moments are soft parts of the voice, so only the very
    # quietest say something: the background can't be louder than they are.
    return percentile(heard, 0.02)


class Judgement:
    """What the numbers say. All levels are in dB."""

    def __init__(self, pieces):
        whole = [[db(p) for p in smooth(piece[0], 5)] for piece in pieces]
        heard = [level for piece in whole for level in piece if level > SILENT]
        self.noise = self.echo = "can't tell"
        self.reason = ""
        self.gap = self.fall = 0.0
        self.quiet = self.voice = self.loud = SILENT
        self.whole = whole
        if len(heard) * FRAME < 3:
            total = sum(len(piece) for piece in whole) * FRAME
            self.reason = ("there is less than 3 seconds of sound in it" if total < 3
                           else "it is silent, or nearly silent")
            return
        self.quiet = background(heard)
        self.loud = percentile(heard, 0.98)
        spoken = [level for level in heard if level > self.loud - 15]
        self.voice = sum(spoken) / len(spoken)
        self.gap = self.voice - self.quiet
        if self.gap < NO_VOICE:
            self.reason = ("the sound stays equally loud all the time, so no talking "
                           "stands out from the background")
            return
        self.noise = ("little" if self.gap >= LITTLE_NOISE
                      else "some" if self.gap >= SOME_NOISE else "a lot")
        self.judge_echo(pieces)

    def judge_echo(self, pieces):
        falls, gaps = [], []
        for band in range(1, BANDS):
            drops, levels = [], []
            for piece in pieces:
                short = [db(p) for p in smooth(piece[band], 2)]
                levels += short
            top = percentile(levels, 0.98)
            floor = percentile(levels, 0.05)
            for piece in pieces:
                short = [db(p) for p in smooth(piece[band], 2)]
                # The end of a sound at i, and the same place 50 to 70 ms later.
                drops += [short[i] - max(short[i + 6], short[i + 7])
                          for i in range(len(short) - 7) if short[i] > top - 12]
            if len(drops) >= 100:
                falls.append(percentile(drops, 0.99))
                gaps.append(top - 6 - floor)
        if len(falls) < 2:
            return
        self.fall = sorted(falls)[len(falls) // 2]
        room = sorted(gaps)[len(gaps) // 2]
        if self.fall >= LITTLE_ECHO:
            self.echo = "little"
        elif room < self.fall + 4:
            pass  # the noise fills the pauses, so an echo can't be heard apart
        else:
            self.echo = "some" if self.fall >= SOME_ECHO else "a lot"


# --- Learning the noise ------------------------------------------------------

def fourier(values):
    """Fast Fourier transform. The length has to be a power of two."""
    count = len(values)
    if count == 1:
        return list(values)
    even, odd = fourier(values[::2]), fourier(values[1::2])
    turn = [cmath.exp(-2j * math.pi * k / count) * odd[k] for k in range(count // 2)]
    return ([even[k] + turn[k] for k in range(count // 2)]
            + [even[k] - turn[k] for k in range(count // 2)])


def spectrum(values):
    """Power per frequency step, scaled so that hiss of power P reads P everywhere."""
    count = len(values)
    window = [0.5 - 0.5 * math.cos(2 * math.pi * i / count) for i in range(count)]
    weight = sum(w * w for w in window)
    found = fourier([v * w for v, w in zip(values, window)])
    return [abs(x) ** 2 / weight for x in found[:count // 2]]


def hum_lines(recording, judgement):
    """Mains hum: steady tones at 50 or 60 Hz and their multiples."""
    size = 1024  # at 1024 numbers a second, one step is exactly 1 Hz
    windows = []
    for start, length in recording.pieces():
        numbers = decode(recording.path, recording.track,
                         "aresample=%d,aformat=sample_fmts=fltp:channel_layouts=mono[out]" % size,
                         start, length)
        windows += [spectrum(numbers[i:i + size])
                    for i in range(0, len(numbers) - size + 1, size)]
    if len(windows) < 6:
        return []
    # A tone that is always there also shows in the quietest seconds.
    steady = [percentile([w[f] for w in windows], 0.1) for f in range(size // 2)]
    best = []
    for base in (50, 60):
        lines = []
        for f in range(base, 481, base):
            peak = max(steady[f - 1:f + 2])
            around = sorted(steady[f - 9:f - 3] + steady[f + 4:f + 10])
            level = db(peak * 3 / size)  # the power of the tone itself
            if db(peak) - db(around[len(around) // 2]) >= 10 and level > judgement.voice - 50:
                lines.append(f)
        if len(lines) > len(best):
            best = lines
    return best if len(best) >= 2 or best in ([50], [60], [100], [120]) else []


def noise_centres():
    """The 15 bands of ffmpeg's afftdn filter, by the same rounding it uses."""
    centres = [80]
    while len(centres) < 15:
        c = round(1.5 * centres[-1] + 5)
        centres.append(10 * (c // 10) if c < 1000 else 50 * ((c + 20) // 50) if c < 5000
                       else 100 * ((c + 45) // 100) if c < 15000 else 1000 * ((c + 495) // 1000))
    return centres


def quiet_moments(judgement, pieces, wanted=2.0):
    """Start and length of the longest stretches with only background in them."""
    found = []
    for (start, _), levels in zip(pieces, judgement.whole):
        run_start = None
        for i, level in enumerate(levels + [0.0]):
            if SILENT < level < judgement.quiet + 3:
                run_start = i if run_start is None else run_start
            elif run_start is not None:
                length = (i - run_start) * FRAME
                if length >= 0.15:
                    found.append((length, start + run_start * FRAME))
                run_start = None
    chosen, total = [], 0.0
    for length, start in sorted(found, reverse=True)[:6]:
        chosen.append((start, min(length, wanted - total)))
        total += length
        if total >= wanted:
            break
    return chosen


def learn_noise(recording, judgement, before):
    """The noise in each of the filter's bands, in the filter's own scale."""
    size = 2048
    powers = [0.0] * (size // 2)
    windows = 0
    lead = 0.5  # lets the filters in `before` settle
    for start, length in quiet_moments(judgement, recording.pieces()):
        early = min(lead, start)
        numbers = decode(recording.path, recording.track,
                         "aformat=sample_fmts=fltp,%s[out]" % before,
                         start - early, early + length)
        for channel in range(recording.channels):
            one = numbers[channel::recording.channels][int(early * recording.rate):]
            for i in range(0, len(one) - size + 1, size // 2):
                part = spectrum(one[i:i + size])
                if db(sum(part) / len(part)) > -100:
                    powers = [a + b for a, b in zip(powers, part)]
                    windows += 1
    if not windows:
        raise Problem("There is no pause long enough to hear the noise by itself, so the "
                      "free filter can't tell the noise from the voice.")
    step = recording.rate / size
    bands = []
    for centre in noise_centres():
        low = int(centre / 1.224745 / step)
        high = max(low + 1, int(centre * 1.224745 / step))
        part = powers[max(1, low):high]
        # The filter's own scale reads 3 dB lower than the power of the noise.
        bands.append(db(sum(part) / len(part) / windows) - 3 if part else None)
    known = [b for b in bands if b is not None]
    return [b if b is not None else known[-1] for b in bands]


def noise_filter(bands, reduction):
    lifted = [b + ABOVE_NOISE for b in bands]
    floor = max(sum(lifted) / len(lifted), max(lifted) - 24)
    floor = min(-20, max(-80, round(floor)))
    shape = "|".join("%d" % min(24, max(-24, round(b - floor))) for b in lifted)
    return "afftdn=nr=%d:nf=%d:nt=c:bn=%s" % (reduction, floor, shape)


def filter_delay(rate):
    """How many samples late this ffmpeg's afftdn hands the sound back.

    From version 5.1 or so it is 25 ms, and ffmpeg doesn't correct it. So one
    click goes through the filter, to see where it comes out.
    """
    click = rate // 2
    data = run([find("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-f", "lavfi",
                "-i", "aevalsrc=exprs='if(eq(n,%d),0.5,0)':s=%d:d=1" % (click, rate),
                "-af", "afftdn=nr=1:nf=-80", "-f", "f32le", "-"])
    numbers = array.array("f")
    numbers.frombytes(data[:len(data) // 4 * 4])
    if sys.byteorder == "big":
        numbers.byteswap()
    loudest = max(range(len(numbers)), key=lambda i: abs(numbers[i])) if numbers else 0
    late = loudest - click
    if not 0 <= late <= rate // 5 or abs(numbers[loudest]) < 0.05:
        raise Problem("This version of ffmpeg handles timing in a way this script doesn't "
                      "know, so the sound could end up out of step. A current version of "
                      "ffmpeg should work.")
    return late


# --- Writing the new file ----------------------------------------------------

MP4_FAMILY = (".mp4", ".m4a", ".m4v", ".mov", ".3gp", ".mkv", ".ts", ".mts", ".m2ts", ".aac")


def new_sound(recording):
    """The encoder for the new sound, and the ending of the new file."""
    ending = os.path.splitext(recording.path)[1].lower()
    codec = recording.stream.get("codec_name", "")
    listed = run([find("ffmpeg"), "-hide_banner", "-encoders"]).decode("utf-8", "replace")
    encoders = {line.split()[1] for line in listed.splitlines() if len(line.split()) > 1}
    was = int(number(recording.stream.get("bit_rate")))

    def rate_for(each, most):
        return ["-b:a", str(min(most, max(was, each * recording.channels)))]

    if (codec.startswith("pcm_") or codec in ("flac", "alac")) and codec in encoders:
        return ["-c:a", codec], ending
    if codec == "mp3" and "libmp3lame" in encoders:
        return ["-c:a", "libmp3lame"] + rate_for(96000, 320000 if recording.rate >= 32000
                                                 else 160000), ending
    if codec == "opus" and "libopus" in encoders:
        return ["-c:a", "libopus"] + rate_for(64000, 256000 * recording.channels), ending
    if codec == "vorbis":
        if "libvorbis" in encoders:
            return ["-c:a", "libvorbis"] + rate_for(96000, 240000 * recording.channels), ending
        if "libopus" in encoders:
            return ["-c:a", "libopus"] + rate_for(64000, 256000 * recording.channels), ending
    aac = ["-c:a", "aac"] + rate_for(96000, 256000 * recording.channels)
    if codec == "aac" or ending in MP4_FAMILY:
        return aac, ending
    return aac, ".mkv" if recording.has_picture else ".m4a"


def free_name(folder, stem, ending):
    """name-clean.mp4, or name-clean-2.mp4 when that is taken. Reserved at once."""
    count = 1
    while True:
        name = "%s-clean%s%s" % (stem, "" if count == 1 else "-%d" % count, ending)
        path = os.path.join(folder, name)
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            return path
        except FileExistsError:
            count += 1


def keep(draft, folder, stem, ending):
    """Gives the finished file its name."""
    target = free_name(folder, stem, ending)
    try:
        os.replace(draft, target)
    except OSError:
        os.remove(target)
        raise
    return target


def write_copy(recording, sound, inputs, encoder, target):
    """The same file with new sound: picture, subtitles and other tracks are copied."""
    command = [find("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-y",
               "-i", safe(recording.path)] + inputs + ["-filter_complex", sound]
    kept = [s for s in recording.streams if s.get("codec_type") in ("video", "audio", "subtitle")]
    names = ["-map_metadata", "0"]
    for place, stream in enumerate(kept):
        command += ["-map", "[clean]" if stream is recording.stream else "0:%d" % stream["index"]]
        names += ["-map_metadata:s:%d" % place, "0:s:%d" % stream["index"]]
    mine = recording.track
    command += names + ["-c", "copy"]
    codec, rest = encoder[1], encoder[2:]
    command += ["-c:a:%d" % mine, codec]
    if rest:
        command += ["-b:a:%d" % mine, rest[1]]
    if recording.stream.get("disposition", {}).get("default"):
        command += ["-disposition:a:%d" % mine, "default"]
    if target.endswith(".wav"):
        command += ["-rf64", "auto"]
    run(command + ["-max_muxing_queue_size", "4096", safe(target)])


def shift(recording, judgement, made):
    """Seconds the new sound comes late. Tells whether lips stay in step."""
    rate, reach = 2000, 160
    chain = ("aresample=%d,aformat=sample_fmts=fltp:channel_layouts=mono,"
             "highpass=f=250,lowpass=f=800[out]" % rate)
    # Ten seconds around the loudest moment.
    best, where = -999.0, 0.0
    for (start, _), levels in zip(recording.pieces(), judgement.whole):
        for i, level in enumerate(levels):
            if level > best:
                best, where = level, start + i * FRAME
    start = max(0.0, where - 5)
    old = decode(recording.path, recording.track, chain, start, 10)
    new = decode(made.path, recording.track, chain, start, 10)
    count = min(len(old), len(new)) - 2 * reach
    if count < rate:
        raise Problem("The new sound is shorter than the original.")
    middle = old[reach:reach + count]
    scores = [sum(map(operator.mul, middle, new[reach + lag:reach + lag + count]))
              for lag in range(-reach, reach + 1)]
    top = max(range(len(scores)), key=scores.__getitem__)
    return (top - reach) / rate - (made.picture_start() - recording.picture_start())


def new_length_ok(recording, made):
    return abs(made.seconds - recording.seconds) <= max(0.15, recording.seconds * 0.0002)


# --- The two commands --------------------------------------------------------

def how_long(seconds):
    whole = int(round(seconds))
    hours, minutes, rest = whole // 3600, whole // 60 % 60, whole % 60
    parts = ["%d h" % hours] * bool(hours) + ["%d min" % minutes] * bool(hours or minutes)
    return " ".join(parts + ["%d s" % rest])


COMES_AND_GOES = "Noise that comes and goes, such as traffic or a door, isn't measured."
NOISE_WORDS = {
    "little": "little. The quietest moments are really quiet.",
    "some": "some. It can be heard under the voice.",
    "a lot": "a lot. It is heard clearly next to the voice."}
ECHO_WORDS = {
    "little": "little or none.",
    "some": "some. The room can be heard.",
    "a lot": "a lot. The voice sounds far away or hollow.",
    "can't tell": "can't tell. The noise covers the pauses, where an echo would be heard."}


def describe(recording, judgement, hum):
    print("File: %s, %s, %s" % (os.path.basename(recording.path), how_long(recording.seconds),
                                "video with sound" if recording.has_picture else "sound only"))
    if len(recording.sound) > 1:
        print("Sound tracks: %d. This is about track %d, counted from 0."
              % (len(recording.sound), recording.track))
    if judgement.reason:
        print("Result: can't tell what is wrong with it, because %s." % judgement.reason)
        return
    print("Background noise: %s The voice is %d dB louder than the background."
          % (NOISE_WORDS[judgement.noise], round(judgement.gap)))
    print("Hum from the power line: %s"
          % ("yes, at %s Hz." % ", ".join(map(str, hum)) if hum else "none found."))
    print("Echo: %s" % ECHO_WORDS[judgement.echo])


def examine(options):
    recording = Recording(options.file, options.track)
    judgement = Judgement(listen(recording))
    hum = [] if judgement.reason else hum_lines(recording, judgement)
    return recording, judgement, hum


def check(options):
    recording, judgement, hum = examine(options)
    describe(recording, judgement, hum)
    if judgement.reason:
        return
    noisy = judgement.noise != "little" or hum
    echoing = judgement.echo in ("some", "a lot")
    if noisy and echoing:
        print("Next: \"clean\" can lower the noise. The echo will stay, because this tool "
              "can't remove echo.")
    elif noisy:
        print("Next: \"clean\" can lower the noise.")
    elif echoing:
        print("Next: nothing this tool can improve. What disturbs here is echo, and this "
              "tool can't remove echo.")
    elif judgement.echo == "can't tell":
        print("Next: nothing this tool can improve. There is almost no steady noise. %s" % COMES_AND_GOES)
    else:
        print("Next: nothing this tool can improve. It found no steady noise and no echo. %s"
              % COMES_AND_GOES)


def place(options, recording):
    """The folder for the new file, once it is clear that the file fits there."""
    folder = os.path.abspath(options.folder or os.path.dirname(recording.path))
    if not os.path.isdir(folder):
        raise Problem("There is no folder at %s." % folder)
    if not os.access(folder, os.W_OK):
        raise Problem("This folder can't be written to: %s. Another one can be given with "
                      "--folder." % folder)
    spare = shutil.disk_usage(folder).free
    if spare < os.path.getsize(recording.path) * 1.2 + 50e6:
        raise Problem("There isn't enough free space in %s for a second copy." % folder)
    return folder


def clean(options):
    recording, judgement, hum = examine(options)
    describe(recording, judgement, hum)
    if judgement.reason:
        raise Problem("Without a clear difference between voice and background there is "
                      "nothing safe to remove.")
    if judgement.noise == "little" and not hum and not options.strength:
        print("Nothing was saved, because there is almost no steady noise to remove.")
        if judgement.echo in ("some", "a lot"):
            print("What disturbs here is echo, and this tool can't remove echo.")
        return

    folder = place(options, recording)
    first = options.strength or ("strong" if judgement.noise == "a lot" else "normal")
    order = ["strong", "normal", "light"]
    tries = order[order.index(first):]
    encoder, ending = new_sound(recording)
    stem = os.path.splitext(os.path.basename(recording.path))[0]
    work = tempfile.mkdtemp(prefix=".cleaning-", dir=folder)
    try:
        draft = os.path.join(work, "clean" + ending)
        make = prepare(recording, judgement, hum, options, work)
        for strength in tries:
            sound, inputs = make(STRENGTH[strength])
            write_copy(recording, sound, inputs, encoder, draft)
            result = compare(recording, judgement, draft)
            if abs(result["voice"]) <= MOST_VOICE_CHANGE:
                break
        else:
            raise Problem("Even the gentlest setting changed the voice itself, so the result "
                          "was thrown away.")
        if result["gain"] < LEAST_GAIN and not hum:
            raise Problem(
                "The free filter made almost no difference (%d dB), so the result was thrown "
                "away. This filter is made for steady noise such as a fan or hiss. Traffic, "
                "keyboards, other voices and music change all the time, and it can't follow "
                "them." % max(0, round(result["gain"])))
        target = keep(draft, folder, stem, ending)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print("Saved: %s" % target)
    print("The original was not changed.")
    print("Background noise: %d dB below the voice before, %d dB now. The voice is as loud as "
          "before." % (round(judgement.gap), round(judgement.gap + result["gain"])))
    if result["gain"] < SMALL_GAIN and not hum:
        print("That is a small improvement, and most of the noise can still be heard. This free "
              "filter is made for steady noise.")
        if first == "strong":
            print("The strongest setting was tried, so another setting won't do better.")
    if recording.has_picture:
        print("The picture was copied as it was. Picture and sound are in step.")
    if judgement.echo in ("some", "a lot"):
        print("The echo is still there. This tool can't remove echo.")
    if ending != os.path.splitext(recording.path)[1].lower():
        print("The new file is %s, because the old kind of file can't hold the new sound."
              % ending[1:].upper())
    if any(s.get("codec_type") not in ("video", "audio", "subtitle") for s in recording.streams):
        print("Extra data in the original, such as camera sensor data, was not copied.")


def prepare(recording, judgement, hum, options, work):
    """Gives back a function: strength in dB -> ffmpeg filter and extra inputs."""
    if options.deep_filter:
        return with_deep_filter(recording, options.deep_filter, work)
    before = ",".join(["highpass=f=70"]
                      + ["bandreject=f=%d:t=h:w=4" % f for f in hum if f > 70])
    bands = learn_noise(recording, judgement, before)
    late = filter_delay(recording.rate)

    def make(reduction):
        steps = [IN_PLACE, before]
        if late:  # the delay is added at the end and cut off at the start
            steps += ["apad=pad_len=%d" % late, noise_filter(bands, reduction),
                      "atrim=start_sample=%d" % late, "asetpts=PTS-STARTPTS"]
        else:
            steps.append(noise_filter(bands, reduction))
        return "[0:a:%d]%s%s[clean]" % (recording.track, ",".join(steps), depth(recording)), []
    return make


def depth(recording):
    """Keeps a 16-bit FLAC or ALAC at 16 bits."""
    if recording.stream.get("codec_name") in ("flac", "alac") and \
            str(recording.stream.get("sample_fmt", "")).startswith("s16"):
        return ",aformat=sample_fmts=s16|s16p"
    return ""


def with_deep_filter(recording, program, work):
    """The separate DeepFilterNet program, when the person has it."""
    path = shutil.which(program) or program
    if not os.access(path, os.X_OK) or os.path.isdir(path):
        raise Problem("There is no program at %s." % program)
    if recording.seconds > 3600:
        raise Problem("DeepFilterNet reads the whole recording into memory, so this script "
                      "uses it only for recordings of up to an hour.")
    if shutil.disk_usage(work).free < recording.seconds * 96000 * recording.channels * 3:
        raise Problem("There isn't enough free space for the working files.")
    plain = os.path.join(work, "sound.wav")
    run([find("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-i", safe(recording.path),
         "-map", "0:a:%d" % recording.track, "-af", IN_PLACE + ",aresample=48000",
         "-c:a", "pcm_s16le", safe(plain)])
    done = {}

    def make(reduction):
        out = os.path.join(work, "out-%d" % reduction)
        if reduction not in done:
            os.mkdir(out)
            limit = {STRENGTH["light"]: "12", STRENGTH["normal"]: "24"}.get(reduction, "100")
            run([path, "-D", "-a", limit, "-o", out, plain])
            done[reduction] = os.path.join(out, "sound.wav")
        chain = "[1:a:0]aresample=%d%s[clean]" % (recording.rate, depth(recording))
        return chain, ["-i", safe(done[reduction])]
    return make


def compare(recording, judgement, draft):
    """Listens to the new file before it is kept."""
    made = Recording(draft)
    if len(made.sound) != len(recording.sound) or made.has_picture != recording.has_picture:
        raise Problem("The new file is missing a track, so it was thrown away.")
    if not new_length_ok(recording, made):
        raise Problem("The new file is not as long as the original, so it was thrown away.")
    late = shift(recording, judgement, made)
    if abs(late) > (MOST_SHIFT if recording.has_picture else MOST_SHIFT_ALONE):
        raise Problem("The new sound was %d ms out of step with the original, so it was "
                      "thrown away." % round(late * 1000))
    after = [[db(p) for p in smooth(piece[0], 5)]
             for piece in listen(recording, draft, recording.track)]
    voice, quiet = [], []
    for old, new in zip(judgement.whole, after):
        for a, b in zip(old, new):
            if a > judgement.loud - 15:
                voice.append(b - a)
            elif SILENT < a < judgement.quiet + 3:
                quiet.append(b - a)
    voice_change = sum(voice) / len(voice)
    quiet_change = sum(quiet) / len(quiet) if quiet else 0.0
    return {"voice": voice_change, "gain": voice_change - quiet_change}


def main(words=None):
    parser = argparse.ArgumentParser(
        prog="clean_audio.py",
        description="Check and clean the sound of a recording of someone talking. "
                    "Runs on this computer and never changes the original.")
    parser.add_argument("job", choices=("check", "clean"),
                        help="check: say what is wrong. clean: also save a clean copy")
    parser.add_argument("file", help="the recording, sound or video")
    parser.add_argument("--strength", choices=tuple(STRENGTH),
                        help="how much noise to take out. Left out, it depends on the noise")
    parser.add_argument("--folder", help="where to save. Left out, next to the original")
    parser.add_argument("--track", type=int, help="which sound track, counted from 0")
    parser.add_argument("--deep-filter", metavar="PROGRAM",
                        help="use the separate DeepFilterNet program at this place")
    options = parser.parse_args(words)
    # Stopped from outside: leave through the clean-up, so no working files stay behind.
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: sys.exit(143))
    try:
        (check if options.job == "check" else clean)(options)
        return 0
    except Problem as problem:
        print("Problem: %s" % problem)
        print("Nothing was saved. The original was not changed.")
        return 1


if __name__ == "__main__":
    # Names in any language, also in a window that isn't set to Unicode.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
