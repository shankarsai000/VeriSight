# Native C++ Structural Verifier (`open-source-parsers/jsoncpp`)

Standalone C++17 bundle structural verifier built against [`open-source-parsers/jsoncpp`](https://github.com/open-source-parsers/jsoncpp).

It strictly parses `manifest.json` and every `pairs/*.json` file using `Json::CharReaderBuilder` (`strictRoot = true`, `rejectDupKeys = true`), validates twin invariants (`edit_distance == 1`, identical `prompt_text`, distinct `expected_answer`, passing `audit_receipt`, normalized `[0, 1000]` `target_polygon_norm` vertices), and emits a JSON report via `Json::StreamWriterBuilder`.

## Build

```bash
cmake -S native/jsoncpp_verifier -B native/jsoncpp_verifier/build
cmake --build native/jsoncpp_verifier/build --config Release
```

## Run directly or via Python CLI

```bash
./native/jsoncpp_verifier/build/Release/verisight_jsoncpp_check data/golden_bundle
# or via verisight-inspect (pallets/click)
verisight-inspect check-twins --input data/golden_bundle --native
```
