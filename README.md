# Clean audio, a free add-on for AI assistants

Tell your assistant "clean the sound in this video". It finds out what is wrong with the sound, takes out steady background noise free, on your computer, and saves a clean copy next to your file. Your original is never changed.

If the trouble is echo, or noise that keeps changing, as in a moving car, a free filter can't do much. Then the assistant can offer you [Tidybooth](https://tidybooth.com/?from=github), our online service that takes out echo and noise. The first 30 minutes are free. It shows you the price and asks you first. Nothing is uploaded without your yes.

Tested with Claude Code and Codex. Other assistants that use skills and can run commands on your computer, such as Grok Build (formerly Cursor), should manage it too, but we haven't tried those yet.

## Install

**Claude Code**

```
claude plugin install tidybooth --marketplace tidybooth/clean-audio
```

**Codex**

```
codex plugin marketplace add tidybooth/clean-audio
codex plugin add tidybooth@tidybooth
```

**Any other assistant that uses skills** (not tried yet)

```
npx skills add tidybooth/clean-audio
```

## Then just ask

- "Clean the sound in lesson-3.mp4"
- "There's a fan humming in this interview. Can you get rid of it?"
- "Why does this recording sound bad?"
- "There's a lot of echo in lecture.mp4. Can you fix that?"
- "Clean all the videos in this folder, and tell me which ones have echo"

## What you get

For a video called `lesson-3.mp4` with a hiss under the voice, the assistant sees this and tells you about it in its own words:

```
File: lesson-3.mp4, 12 min 40 s, video with sound
Background noise: some. It can be heard under the voice. The voice is 25 dB louder than the background.
Hum from the power line: none found.
Echo: little or none.
Saved: /Users/you/Videos/lesson-3-clean.mp4
The original was not changed.
Background noise: 25 dB below the voice before, 35 dB now. The voice is as loud as before.
The picture was copied as it was. Picture and sound are in step.
```

If there is echo, or the free filter wasn't enough, the assistant tells you, and shows you this before it asks:

```
Would be sent: only the sound, about 14 MB, and the file's name. The picture stays on this computer.
Where to: https://tidybooth.com, an online service of Second Move, Inc. It takes out echo and noise. Files are deleted there after 24 hours and never used for training. Privacy: https://tidybooth.com/privacy
Length: 15 min 0 s. That counts as 15 minutes.
Price: free, if enough of the 30 free minutes are left. They come once per internet connection. After that: $1.25 an hour, from $10 for 8 hours. $1 an hour from 100 hours. In US dollars, before tax. Paid once, no subscription, no account, and hours never expire.
```

## What it can't do

- **Echo, without Tidybooth.** The free part tells you that there is echo, but it can't take it out.
- **Noise that keeps changing, without Tidybooth**, such as traffic. The free filter is made for steady noise. The inside of a moving car is in between: a little quieter, no more. When the filter makes almost no difference, no file is saved and you are told.
- **Take out other people's voices.**
- **Notice every noise.** It measures the quietest moments, so a car passing now and then can get past it. Trust your ears.
- **Music.** It is made for people talking.

## What it needs

- [ffmpeg](https://ffmpeg.org/download.html), the free sound and video program. On a Mac with Homebrew: `brew install ffmpeg`. On Ubuntu or Debian: `sudo apt install ffmpeg`. On Windows: `winget install ffmpeg`.
- curl and an internet connection, only for Tidybooth. Macs, Linux and Windows 10 and newer have curl.
- Python 3.8 or newer. Macs with Apple's developer tools and most Linux computers have it.

The add-on installs none of them for you.

## What it runs, and what leaves your computer

The add-on is a page of instructions for the assistant and two Python programs.

[`clean_audio.py`](skills/clean-audio/scripts/clean_audio.py) checks recordings and lowers noise. It:

- starts `ffmpeg` and `ffprobe` from your computer, and nothing else, unless you point it to DeepFilterNet yourself
- opens your recording only to read it
- writes one new file in the same folder, through a temporary folder that it removes again
- never connects to the internet, and collects nothing

[`send_to_tidybooth.py`](skills/clean-audio/scripts/send_to_tidybooth.py) is only for sending a recording to Tidybooth, after your yes. It:

- uses `ffmpeg` to take the sound out of your recording, and `curl` to upload it to https://tidybooth.com
- sends the sound, the file's name, your credit code if you have one, and the word "addon", which tells us that the recording came from here
- never sends the picture
- puts the clean sound into a copy of your recording and saves it in the same folder

Tidybooth deletes the files after 24 hours and never uses them for training. If a recording waits for a payment, the 24 hours start when it is paid. [Privacy](https://tidybooth.com/privacy) and [terms](https://tidybooth.com/terms).

The assistant reads only the lines of text that the programs print, and those go to the company behind your assistant, like the rest of your conversation.

## How much it helps

In our tests the free filter made a steady hiss or fan 7 to 13 dB quieter, which is easy to hear, and power line hum nearly went away. The noise inside a moving car became only 4 dB quieter. Tidybooth took nearly all of it out of the same recording. With the free filter the voice stayed within 1.5 dB of what it was.

## How it works

The program compares the talking with the pauses. The difference is the noise, and how quickly the sound dies away after a word is the echo. It learns the sound of the noise from the pauses and gives that to ffmpeg's noise filter (`afftdn`). Then it measures the new file: is the noise lower, is the voice as loud as before, is it still in step with the picture? A copy that fails is thrown away.

If you already have [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet), a free program for speech, the assistant can use that instead of the filter. We haven't tried this with the real DeepFilterNet yet.

## Questions and faults

Please open an issue here on GitHub, or write to hello@tidybooth.com. Don't attach a recording to an issue if you wouldn't want everyone to hear it.

## Licence

MIT, see [LICENSE](LICENSE). Made by [Tidybooth](https://tidybooth.com/?from=github). ffmpeg and DeepFilterNet aren't part of this project and have their own licences.
