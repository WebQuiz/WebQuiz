# Browser and screen-reader checks

The automated suite uses native Chrome, Firefox, Edge and Safari through
Selenium. It exercises keyboard Start, numerical marking, choices, settings,
narrow layouts, saved progress and completion. Checksum-pinned axe-core scans
WCAG A/AA rules before Start, after answers, with settings open and after
completion. Reports retain violations and checks needing human review.
Passing automated checks is not a claim of WCAG conformance.

```sh
./check_release --browsers -w 8
python3 -B tools/check_browsers.py --only firefox --only edge --jobs 2
python3 -B tools/check_browsers.py --only safari --jobs 1
```

Chrome scans every theme and French/Arabic fixtures. Other browsers are explicit
selections; missing selected browsers fail clearly. Safari requires macOS and
**Allow Remote Automation** (`safaridriver --enable`); it is visible native
Safari. Firefox and Edge use their installed browsers and Selenium-managed
drivers. CI selects Firefox on Linux, Edge on Windows and Safari on macOS.

## Human screen-reader checks

Prepare a reproducible public fixture, then serve it on localhost:

```sh
uv run --no-project --script tests/browser_platforms.py --prepare /tmp/webquiz-a11y
python3 -m http.server 8000 --bind 127.0.0.1 --directory /tmp/webquiz-a11y
```

Open `http://127.0.0.1:8000/default.html`; also check `darkblue.html`,
`french.html` and `arabic.html`. Preparation downloads verified math assets once;
`--asset-cache DIR` reuses an existing cache. Only public files are written.

Use VoiceOver/Safari on macOS and NVDA/Firefox or Edge on Windows. Record all
versions. Use normal keyboard controls and screen-reader navigation commands;
enable Safari keyboard navigation to all controls if needed.

1. Read the title, instructions and name label. Activate Start by keyboard;
   confirm useful focus on the first question.
2. Enter `4` for Q1 and check it. Verify its input label and spoken feedback;
   the visible star must not be the only result information.
3. Enter `sqrt(4)` for Q2. Check that waiting for numerical marking is
   understandable and that its result is announced once.
4. Inspect Q3's radio labels and choose the true statement. Navigate questions
   and browser Back/Forward without losing context.
5. Open settings, inspect labels, enlarge text and increase spacing. Close with
   Escape and confirm focus returns to the gear without a keyboard trap.
6. Reload and confirm answers resume. Finish and inspect completion/results
   and the answer-download control where available.
7. Repeat at browser zoom 200% and in a narrow window. Check reading order,
   clipping and scrolling. Repeat Arabic with a suitable speech voice, noting
   any unavailable voice support.

Record **pass**, **fail** or **not tested** for each case, with observed speech,
focus and reproduction steps for failures:

| Date | OS | Browser/version | Screen reader/version | Fixture/scenario | Result | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| | | | | | not tested | |

Automated runs never mark these human checks as passed. Actual LMS-hosted SCORM
attempts require their own institutional test.
