# What changes when the coordinator reads a brief?

[中文说明](#中文说明) · [Measurements and output fingerprints](preview-tokens.json) · [Benchmark source](../preview_tokens.py)

![Full and brief previews for a fictional map review](../../docs/assets/en/preview-tokens.svg)

In [Atlas](../../examples/context_demo.py), a reviewer needs to check a release claim about offline maps. The coordinator wants to verify the handoff version and budget. The full preview includes the request body, context and internal metadata. The brief shows the selected worker, mode, size, budget remaining, fingerprints and counts of changed or omitted entries.

| Same Atlas task, second knowledge edition | Full | Brief |
| --- | ---: | ---: |
| CLI output, in tokens | 1,088 | 212 |
| Handoff body, in UTF-8 bytes | 798 | 798 |

The 876-token difference (80.5%) applies when the coordinator would otherwise include the complete terminal output in context. The comparison covers one fictional example, with an explicit offline worker and no `--out` argument in either measured command. There are no model calls. Actual context use depends on truncation, caching, tool framing and whether the coordinator later reads the source. A workflow that already uses `--out` alone prints just a file reference and may use fewer tokens than the brief.

The test also runs `--brief --out private.json` separately. It checks that the saved file matches the full preview and that the prompt digest and packet ID agree. Opening the complete version remains necessary for approval. Only that full preview can accompany a receipt. The brief never changes the recipient’s input.

## Reproduce

From the repository root, run the offline check with Python 3.9 or newer. It runs the CLI, normalizes line endings to LF, compares the SHA-256 of both outputs against the published fingerprints and verifies both charts. It needs no tokenizer.

```sh
python3 -BS evaluation/preview_tokens.py
```

To count again and regenerate the JSON and SVG files, use Python with `tiktoken==0.14.0`. The first run may download the package and the public encoding data. The script counts stdout including its final newline with `o200k_base`.

```sh
uv run --with tiktoken==0.14.0 python evaluation/preview_tokens.py --measure
```

## 中文说明

![虚构地图任务的完整预览与简报输出对比](../../docs/assets/zh/preview-tokens.svg)

例子沿用 Atlas 的虚构地图任务。审阅者要判断能否宣称地图支持离线重开。协调者只查版本和预算时，简报会列出接收工具、传递方式、剩余预算、变动数量和校验摘要。完整预览还会显示任务正文和内部资料。

两次测量都指定同一个离线执行者、使用第二版知识档案，均不加 `--out`。按 `o200k_base` 统计终端输出，含末尾换行。简报少了 876 个 Token，降幅为 80.5%。另一次加上 `--brief --out private.json` 保存完整文件，与默认输出逐字对照，并核实包标识和正文摘要。两边的交接正文均为 798 字节。

这个例子只适用于原本会将完整预览放入上下文的情况。只用 `--out` 时终端只回显路径，可能比简报更短。实际用量还受截断、缓存、工具封装和后续回读影响。核准前仍需复核完整原件，简报不能用于登记回执。全程没有调用模型，无法从图中推断账单变化。

在仓库根目录用上方第一条命令离线核验输出和图例。第二条命令重新分词并生成文件，首次使用可能需要下载依赖和编码数据。
