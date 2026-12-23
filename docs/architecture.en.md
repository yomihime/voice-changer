# Where your voice goes

[User guide](README.en.md) · [日本語](architecture.md) · [简体中文](architecture.zh-CN.md) · English

Keep your mic and headphones on the PC in front of you. A second PC can handle the voice conversion.

![Where your voice goes](images/lan-en.svg)

1. **Client**　Captures the mic and routes the result to your call and headphones. This is also where you choose a voice and record.
2. **Server**　Prepares engines and components and sets device permissions and connection limits.
3. **Host**　Routes each session to a Worker and sends audio back to the right window.
4. **Worker**　Synthesizes speech with the selected model. Hybrid can share weights while keeping each voice’s pitch and recent audio separate.

On one PC the audio stays local. Over LAN the other PC receives your original audio, so only pair with a server you trust.

## Can your friends hear it too?

With a virtual cable, select its playback end for Client’s main output and its recording end as your call app’s microphone. Monitor through headphones. If only you can hear the voice, check the input meter in the call app.

![Connect another PC or share with friends](images/shared-en.svg)

[Connect another PC or share with friends](server-gui.en.md) · [Tune latency while gaming](hybrid.en.md) · [What made Hybrid faster?](development/hybrid-optimizations.en.md) · [Engine sources and credits](engine-sources.en.md)
