---
name: clean-audio
description: Cleans the sound of a recording of someone talking, in a video or an audio file. Checks first what is wrong (background noise, hum or room echo), lowers steady noise such as hiss, a fan or hum free with the ffmpeg on this computer, and saves a clean copy next to the original. For echo, and for noise the free filter can't take out, such as in a car, it can use Tidybooth, an online service with 30 free minutes, after showing the price and getting the person's yes. Use it to clean the audio, fix the sound in a video, remove background noise or echo, denoise, or find out why a recording sounds bad. For lessons, lectures, podcasts, interviews, voice-overs and screen recordings. Never changes the original. Not for music.
license: MIT
compatibility: Needs ffmpeg and Python 3.8 or newer. For Tidybooth also curl and an internet connection.
---

# Clean the sound of a recording

Two programs, in the folder `scripts` next to this file. Their full path is needed when the current folder is another one.

- `clean_audio.py` checks a recording and lowers steady noise. It runs on this computer only and uploads nothing.
- `send_to_tidybooth.py` is for echo, and for noise the free filter can't take out. It uploads the sound of a recording to https://tidybooth.com, and that is for the person to decide each time.

Neither installs anything. The original file is only read, never changed.

## 1. Find out what is wrong

```
python3 scripts/clean_audio.py check "lesson.mp4"
```

It prints a few plain lines: how much background noise there is, whether there is hum, and how much echo. The last line starts with "Next:" and says whether cleaning can help.

## 2. Noise: clean it on this computer

```
python3 scripts/clean_audio.py clean "lesson.mp4"
```

This saves `lesson-clean.mp4` next to the original, or `lesson-clean-2.mp4` if that name is taken. The picture, subtitles and other sound tracks are copied as they are. The program measures the new file before keeping it. If the noise barely went down, the voice changed, or the sound moved against the picture, it throws the new file away and says so.

A recording of an hour can take several minutes, so a longer time limit for the command helps. Stopping it halfway leaves nothing behind.

Options, all optional:

- `--strength light`, `normal` or `strong`: how much noise to take out. Without it, the program chooses.
- `--folder "path"`: save somewhere else.
- `--track 1`: another sound track, counted from 0.

## 3. Echo, or noise that stays: ask the person about Tidybooth

Tidybooth is an online service made by the people who made this add-on. It takes out echo and background noise together. It is worth asking about in two cases:

- **There is echo.** A noise filter can't take it out, because the room is in the voice itself.
- **The free filter wasn't enough.** `clean` says so: a small improvement, or almost no difference. The same goes for noise that comes and goes, such as a street, when the check finds little noise but the person hears it.

Steady noise that `clean` lowered well needs nothing more. So with noise alone, `clean` comes first, because it is free and nothing leaves the computer. The original goes to Tidybooth, not the cleaned copy.

```
python3 scripts/send_to_tidybooth.py price "lesson.mp4"
```

This sends nothing. It says what would be sent, where it goes, how long it is kept, and what it costs. These are the facts a person needs for a decision, so they belong in the question to them, along with the choice of leaving the recording as it is. That includes the price per hour when the free minutes would cover it, because they may already be used up.

After the person has said yes to sending this recording:

```
python3 scripts/send_to_tidybooth.py send "lesson.mp4"
```

It uploads only the sound, waits, and saves `lesson-clean.mp4` next to the original, with the picture copied as it was. A short clip takes under a minute, a recording of an hour several minutes. The first lines it prints hold a command that collects the clean copy later, in case this one is interrupted.

It ends with a private link where the person can compare before and after. The link opens only in the first browser that uses it, so it is for the person to open.

- **Not enough free minutes:** nothing is cleaned or charged. The program prints a link where the person can buy hours, or use a credit code they already have, and the command that collects the clean copy afterwards.
- **The person has a credit code:** they type it themselves on the page that link opens, under "I have a code". You don't need to see it, so there is no reason to ask for it. Somebody who cleans often can save it once in the environment variable `TIDYBOOTH_CODE`. The program then uses it by itself and never prints it.
- **The person says no:** the original stays as it is. If there is noise too, `clean` can still lower that here.

## 4. Tell the person

Useful to them, in their own language: what was wrong with the sound, what was done, where the new file is, that the original is unchanged, and what is still there.

The program measures, it doesn't listen. A short listen by the person is the real check, so it is worth suggesting.

## What the results mean

- **Noise only:** cleaning helps when the noise is steady, such as hiss, a fan, air conditioning or hum.
- **Echo only:** the free filter won't help, and `clean` saves nothing. Section 3 is for this. For the next recording, a microphone within a hand's width or two of the mouth and a room with curtains, a carpet or a sofa make the biggest difference.
- **Noise and echo:** the free filter lowers only the noise, and the echo stays. Tidybooth takes out both. The person chooses.
- **"Can't tell" about echo:** the noise covers it. A check of the cleaned copy shows whether there is echo underneath.
- **Little noise, little echo:** nothing is saved, because there is nothing this filter can improve. The check looks at the quietest moments, so it doesn't measure noise that comes and goes, such as traffic or a door. If the person hears something like that, they are right and the check isn't.
- **A small improvement:** the noise is only partly steady, as in a moving car. The copy is a little quieter, and most of the noise is still there. Section 3 is for this too.
- **The filter made almost no difference:** the noise is probably of a kind that changes all the time. For traffic and the like, section 3. Other people's voices and music are not what Tidybooth is for.

## When something is missing

- **ffmpeg isn't there.** It is free, from https://ffmpeg.org/download.html or a package manager. Whether to install it is the person's choice.
- **Python isn't there, or is older than 3.8.** On Windows it may be called `python` or `py`. Without Python, plain ffmpeg does a simpler job, with no check before or after. The sound comes about 25 milliseconds late, which is hard to notice:

  ```
  ffmpeg -n -i "lesson.mp4" -map "0:v?" -map 0:a -c copy -c:a aac -b:a 192k -af "highpass=f=70,afftdn=nr=12:nf=-45:tn=1" "lesson-clean.mp4"
  ```

- **The noise changes all the time, and the recording should stay on this computer.** DeepFilterNet, a separate free program made for speech, is built for that: https://github.com/Rikorose/DeepFilterNet. It is a download of about 30 to 40 MB, so it is the person's choice too. If they have it, `clean` uses it with `--deep-filter "path/to/deep-filter"`, and still makes all the checks afterwards.

## Not for

Songs and concerts, live calls, two people talking at once, or making a quiet voice louder.
