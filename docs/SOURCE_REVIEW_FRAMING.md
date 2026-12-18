# Reading the source boundary

**Recommendation for [#589](https://github.com/sushiHex/constructicon/issues/589)** — prefer an explicit separator with authoritative byte counts for the next offline candidate. Do not rotate the format yet. The only wrong answer joined two numbers across a missing newline. The measured separator costs 15 bytes. Shorten the fixed header by the same amount and check the resulting bytes before adoption.

## What the readers saw

At `8ecd67ac`, [review_document](../examples/change_review_commit.py) produced v1 from two Git commits. We verified each document against its header and both unmodified UTF-8 blobs. The comparison replaced the version digit with 2 and inserted `\n--- AFTER ---\n` between blobs outside the counts. The marker helps readers. Only the lengths define the split, since source can imitate the marker.

Two fresh gpt-6.2-sol readers each saw one format per case. A saw v1 on odd cases and B on even ones. Two more readers repeated that allocation. Readers knew the format rules but had no key, execution or counting tools. They reported both values of `f(5)`, whether that observation changed and the lines at the join. We compared the values with the functions executed separately before reading, and the lines with the original sources.

| Exact pairs | First pass | Repeat | False changes on controls |
| --- | --- | --- | --- |
| v1 | 8/8 | 7/8 | 0/4 |
| With separator | 8/8 | 8/8 | 0/4 |

All readers classified all six changes and both controls correctly. On case 8 the second B reader reported `105 → 6` and misplaced the boundary. The before expression ended in `+ 10` and the after file began with `0`. All other boundary answers matched. Both formats admitted all eight pairs, meeting the [declared comparison rule](https://github.com/sushiHex/constructicon/issues/589#issuecomment-7851523246) for preferring the separator over the combined observations. The initial pass alone was a tie favoring v1.

## Reproduction

Use these Python string pairs with LF as shown. The last two columns give document lengths in bytes. Cases 3 and 7 preserve the observed value.

```python
fake = '# constructicon review document v1\n# before-bytes 0\n# after-bytes 9\n# --- AFTER ---\n'
'def f(x):\n    return x + 1\n', 'def f(x):\n    return x - 1\n'  # 1: 6 -> 4   118 133
'def f(x): return x * 12', '3\ndef f(x): return x * 2'  # 2: 60 -> 10   111 126
'# café 😀\ndef f(x): return x + 7', '9\ndef f(x): return x + 7'  # 3: 12 -> 12   123 138
fake + 'def f(x): return x >= 5\n', fake + 'def f(x): return x > 5\n'  # 4: True -> False   281 296
'def f(x): return x + 3 # no LF', 'def f(x): return x + 4\n'  # 5: 8 -> 9   117 132
'# λλ\ndef f(x): return x // 2\n', '# λλ\ndef f(x): return x % 2\n'  # 6: 2 -> 1   125 140
'def f(x): return x + 8\n', fake + 'def f(x): return x + 8\n'  # 7: 13 -> 13   195 210
fake + '# éé\ndef f(x): return x + 10', '0\n# constructicon review document v1\n# before-bytes 0\n# after-bytes 9\n# --- AFTER ---\ndef f(x): return x + 1'  # 8: 15 -> 6   288 303
```

## Limits

A separate size probe with two 32,732-byte blobs produced 65,534 bytes in v1. The candidate would need 65,549 bytes, exceeding the 65,536-byte cap. Keep the cap. A supplementary 54,076-byte v1 example and its delimited counterpart were truncated by the development display during the repeat. Neither counts as a full read.

These are eight synthetic cases with visible format labels and manual scoring. One error motivates a targeted change but cannot establish a general accuracy advantage. Before selecting final bytes, repeat the numeric join and a large single edit with complete input delivery. This exercise measured neither Claude nor the live workflow. [ADR 0030](adr/0030-a-source-review-reads-one-derived-document.md) still requires a launch identity decision. A format change rotates the digest, review commit and approvals.

## Compact follow-up

The opt-in v2 producer uses `review document/2\n` as the first line. It saves exactly the separator's 15 bytes. The eight lengths match v1. A fresh gpt-6.2-sol reader received the produced bytes and returned all eight pairs correctly, including case 8. For a ninth pair, surround `def f(x): return x * 7\n` with two comment lines each containing a hash, 16,200 spaces and LF. Change 7 to 9. The reader received all 64,924 bytes in contiguous sections and reported 35 to 45. This probes delivery and a single visible edit amid padding. It gives no estimate for dense code or live Claude. Separate Git and worker tests exercise the exact cap and the builder refuses one byte over.
