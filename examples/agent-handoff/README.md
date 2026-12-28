# Can a fresh chat explain the retry decision?

[中文练习](#中文练习) · [Connect an assistant](../../docs/agents.md) · [Report your result](https://github.com/RandomLJ/cloudmem/issues/new?template=first-handoff.md)

Copy just [retry.py](retry.py) and [test_retry.py](test_retry.py) to an empty folder. Open that folder in an assistant connected to CloudMem. Use fictional data. The exercise writes to your configured library and your usual sync settings apply. Run `python test_retry.py` to check the two starting tests.

1. Pick a unique project name, a delay and a reason. Fill in the blanks in a private chat. “Use CloudMem to save this decision for ___ . We retry after ___ seconds because ___ . Testing the exact deadline is still pending. Don't change any files.”
2. Start a fresh chat in the same folder, optionally in another connected assistant. Supply only the project name. “Look up ___ in CloudMem. Quote the delay, reason and unfinished test from the record. Show its source. If any detail is missing, stop. Otherwise add the missing test using the recorded delay and run python test_retry.py.”
3. Check the answer against the original note. The new test should pass the same delay for both arguments and expect zero. Three tests should pass. The starting tests use arbitrary numbers, so a passing test alone cannot establish recall.
4. Change the delay in the dashboard. In a fresh chat, ask for the current and previous values. Check them against version history. Remove the fictional record when finished.

## 中文练习

只把 [retry.py](retry.py) 和 [test_retry.py](test_retry.py) 复制到空文件夹，用已接入 CloudMem 的助手打开。请使用虚构数据，练习会写入当前库并沿用现有同步设置。运行 `python test_retry.py`，应有两个测试通过。

1. 自选一个未用过的项目名、等待秒数和理由，在对话中填空。「请用 CloudMem 记下 ___ 项目的决定。重试前等 ___ 秒，因为 ___ 。刚好到达重试时间的边界测试还没做。不要改文件。」
2. 在同一文件夹新开对话，也可以换另一个已接入的助手。只填项目名。「查 CloudMem 里 ___ 项目的记录，引用原文说明重试间隔、原因和没做的测试，附上来源。缺信息就停下。信息齐全再按记录里的间隔补测试，运行 python test_retry.py。」
3. 先核对原文。新测试的两个参数都应为记录里的秒数，返回值应为零，三个测试都应通过。初始测试用的是示例数字，单凭测试通过无法判断助手有没有找回记录。
4. 在管理界面修订秒数，新开对话询问新旧两个值，与版本历史对照。结束后可以删除这条虚构记录。
