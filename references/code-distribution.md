# Distributing code through a document store

> Code that travels through a document store does not arrive as code. Document stores render
> markdown, and rendering mangles code: indentation goes, markers get eaten, syntax
> highlighting turns your string literals into prose. The file arrives and **will not run**.
>
> This document is method only. It names no product, no platform, no internal decision number,
> and no real project.

## 1. The failure, precisely

The distribution channel for a shared brain is usually a document store, because that is where
the shared documents live. The same channel is then used for the scripts, and it silently
degrades them.

| What the code contains | What arrives |
| --- | --- |
| leading indentation | removed — the function body is no longer a block |
| a double-underscore module marker | one underscore — the module-level name is now undefined |
| an `if` guard around the entry point | the guard's name is broken — the entry point never fires |
| a fenced code block | the fence is treated as markdown structure, not as code |

The result is a file that looks right when skimmed and **fails at the first line that mattered**.
Worse: the copy that arrives broken looks complete. There is no obvious sign that something was
lost — you find out when you run it, and then you have to work out whether the original was
wrong or the transport was.

> **This is why "the file uploaded fine" is not evidence that the file arrived fine.** Uploading
> and reading back are different operations, and only the second one tells you what you have.

## 2. The standard answer, and its limitation

The standard remedy is to ship code as a **fenced code block inside a document**. That survives
rendering, but it does not survive *editing*: a reader who copies the block out of a rendered
page may get it with the fence markers, with smart quotes substituted for straight ones, with
tabs turned into spaces, or with a line wrapped. Every one of those produces a file that looks
fine and does not run.

So the fenced block buys you survival against rendering, and not against editing.

## 3. The robust answer: encode it

Encode the file so that nothing in it can be reinterpreted by a renderer, an editor, or a
transport.

### 3.1 Base64, one payload per line

Base64 output is pure ASCII. It contains no backticks, no asterisks, no pipes, no angle
brackets, no leading whitespace, and no line that a markdown renderer has an opinion about.

```
[L5P 1] IyEvdXNyL2Jpbi9lbnYgcHl0aG9uMwoiIiJTYU5FVU9fU0FNUExFIn0K fd5a24511058eb9b
[L5P 2] aW1wb3J0IHN5cywgcmUsIG9zCnRpbWUgPSBkYXRldGltZS50aW1lKCkgfQpmb3IgbiBpbiByYW5nZSgxMCk6Cg 8c3cb16c923e6202
```

Keep each payload on **one line**. A wrapped payload is a payload that has to be re-joined
before it means anything, and that is one more thing that can go wrong.

### 3.2 The block header carries its own checksum

Every block line carries three things: the resource id, the sequence number, and a checksum of
the payload it carries.

```
[ <resource-id> <sequence> ] <base64-payload> <checksum-first-16>
```

The resource id lets one document carry several files. The sequence number makes the order
explicit and makes a missing block detectable. The checksum makes a corrupted block detectable
**without decoding it**.

### 3.3 Three levels of verification

| Level | What it checks | Fails when |
| --- | --- | --- |
| per block | the checksum of one payload | a single block was altered or truncated |
| per file | total byte count and whole-file digest | blocks were lost, duplicated or reordered |
| executable | the restored file runs and produces its expected output | the content was valid but semantically wrong |

All three must pass before the file is written. **A failed verification must not produce a
partial file** — a half-restored script that looks complete is worse than no file at all,
because the next person has no reason to doubt it.

### 3.4 The decoder is small enough to trust

The decoder is the one piece of code that must not itself be distributed through the same
channel. Keep it:

- a single file, no dependencies;
- short enough to read in one sitting;
- written out in the document as ordinary prose-fenced text, since it is short and a human can
  check it;
- verified against a known-good file every time it runs.

A verification step in the decoder is not optional. It is the difference between "the decoder
reconstructs the file" and "the decoder reconstructs **the same** file".

### 3.5 Verify by digest, not by inspection

The check is a digest comparison. Not "does it look right", not "does it parse" — those pass on
a file that has been subtly altered. Compare the whole-file digest against the value recorded
in the document, and compare the byte count as well.

## 4. When to use this, and when not to

| Situation | Use encoded blocks? |
| --- | --- |
| the script travels through a document store to another machine | **yes** |
| the script is on a package registry or a code host | no — the host serves bytes |
| the script is generated by a build step on the target | no — regenerate it instead |
| the "script" is under 30 lines and mostly data | a fenced block is enough; verify by reading |
| the file is the **only** copy of something important | no — encoding is not a backup |

That last row matters. Encoding is a **transport** technique. It protects a file across a lossy
channel. It does not protect a file from being lost, and it does not create a second source of
truth.

## 5. The self-reference trap

There is one arrangement that cannot work, and it is easy to walk into.

> A verification script that verifies itself.

If script A is packed into an encoded block and script A's job is to check that the encoded
block decodes correctly, then A's own digest is inside the block A is checking. Change A by one
byte — a comment, a wording change — and the digest no longer matches, so A fails on a
perfectly good copy. The only fixes are to exclude A from its own verification, or to accept
that A is verified by a different mechanism.

The general form: **an artifact that contains a digest of itself cannot be self-verifying.**
Decide explicitly which artifact is verified by what, and write that decision down.

## 6. Common mistakes

1. **Assuming upload success implies arrival success.** Read the file back and check it.
2. **Shipping raw code through a document store and trusting it.** The renderer will eat it.
3. **Using a fenced block and calling it robust.** It survives rendering, not editing.
4. **Wrapping a base64 payload across lines.** It has to be rejoined, and rejoining is a step
   that can fail.
5. **Verifying by eye.** Compare digests.
6. **Writing the file even when verification fails.** A partial file that looks complete is the
   most expensive outcome available.
7. **Distributing the decoder through the same channel as the payload.** The decoder is the
   trust anchor; keep it short, inspectable, and separately verified.
8. **Putting a digest of an artifact inside that artifact.** See §5.
9. **Treating encoding as backup.** It is transport protection, not a second copy.

## 7. Boundaries

- This method protects **integrity across a channel that reformats text**. It does not protect
  against a channel that truncates silently and consistently — though the byte-count check
  catches that too.
- The checksums here are **integrity checks against accidental corruption**, not signatures.
  They do not authenticate the author and are not a defence against a deliberate substitute.
- A digest that is published alongside the payload protects against alteration in transit only
  if the digest itself came from a trusted channel.
- This says nothing about **licensing or provenance** of distributed code. Recording who wrote
  what, and under what terms, is a separate discipline.
