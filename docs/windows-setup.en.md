# First voice conversion

[Home](../README.en.md) · [日本語](windows-setup.md) · [简体中文](windows-setup.zh-CN.md) · English

Extract the Windows x64 desktop ZIP to a writable folder and open `Start.bat`. Conversion starts only when you choose to start it. Both apps follow the system language, falling back to Japanese. Settings remembers your manual selection.

## Prepare Server

1. Set up Python and uv under Components. Start each download yourself.
2. Choose RVC Hybrid and install the dependencies you need. You can also import a complete local ZIP.
3. For RVC, add the ContentVec 500 and RMVPE weights. Start the service and wait until it is ready.

## Set up Client

1. Import a trusted RVC v2 PTH or ONNX model or a [Beatrice V2 rc.0 ZIP](hybrid.en.md#beatrice). If you lack a PTH conversion environment, use a compatible ONNX file.
2. Choose your voice, microphone and main output. Use headphones for monitoring.
3. Start conversion. If audio drops out, [adjust the block size or device](hybrid.en.md).

**Using a PTH file**　Hybrid keeps the original PTH and optional index and creates an ONNX copy on first conversion. For the desktop build, install VCC Legacy or RVC Official and its dependencies on the server PC for conversion. Select Hybrid again and restart the service. You can skip this step with compatible ONNX files.

**Connecting to another PC**　Choose an existing voice. Import models locally on the server PC.

[Troubleshooting and backups](faq.en.md)

<a id="shared-rvc"></a>
## Multiple windows and connections

Stop conversion and switch from exclusive to shared mode. With a local connection, Hybrid RVC lets you open separate windows with different voices. Up to five connections are possible, depending on load. If connection fails, check the ports and press F5 in Client. For another PC, [configure LAN access](server-gui.en.md).
