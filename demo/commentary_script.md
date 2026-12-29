# Commentary script

Speaker: Palash Jakhotia. Record over `demo_raw.mp4` (1:58, no sound). The words match `demo.srt` line for line.

Read at a normal pace. Each line fits its time slot with a short breath after it. If you run long, drop the second half of a line rather than rushing.

## 0:00 to 0:15, title card

| Time | On screen | Say |
|---|---|---|
| 0:00.5 | Title card. | This is HonestOdds, the goal calculator that checks its own odds. |
| 0:04.6 | The tuition lines fade in. | Tuition is due in three years. A calculator says you're 87 percent safe. |
| 0:09.6 |  | But was a number like that ever right? We tested it. |

## 0:15 to 0:45, a normal question

| Time | On screen | Say |
|---|---|---|
| 0:15.2 | App appears. Click on Dec 1999 at 0:18. | Say it's December 1999. You have $24,000 and need $22,000. |
| 0:20.2 |  | With 60 percent in stocks, the estimate is a 13 percent chance of falling short. |
| 0:26.0 | Stock slider moves to 100%, then back to 60% at 0:31. | Move everything into stocks, and it rises to 18 percent. |
| 0:31.0 |  | On the right are all five models. They don't agree, and we show that. |
| 0:36.0 | Page has scrolled to the charts. | Here's what really happened next. |
| 0:40.6 |  | The pot ended near $19,200, so the goal was missed. |

## 0:45 to 1:25, stress

| Time | On screen | Say |
|---|---|---|
| 0:45.2 | Back to the top. Volatility spike is pressed at 0:46. | Now add a volatility spike: three wild months for stocks. |
| 0:50.6 |  | The textbook model barely moves: a tenth of a point. |
| 0:55.6 |  | But the market has switched regime, so the app holds back and gives a range. |
| 1:00.2 | Rate shock is pressed. | A rate shock does the same. You get the reason, and no stock share is offered. |
| 1:08.2 | Stale data is pressed. | If the data feed is six months old, it says so and holds back again. |
| 1:16.2 | Broken feed is pressed. | And if an input is missing, there's no number at all. A guess would be worse. |

## 1:25 to 1:45, track record

| Time | On screen | Say |
|---|---|---|
| 1:25.4 | Track record opens. | Here's the track record: every month since 1960. |
| 1:29.8 |  | At three years, the learned pool did about 4 percent worse than the textbook model. |
| 1:34.4 | Scroll to the cost table. | Trading on it didn't pay either, at zero, one or two times the costs. |
| 1:39.6 |  | So the learned pool is shown only when its past record is ahead. |

## 1:45 to 1:58, closing card

| Time | On screen | Say |
|---|---|---|
| 1:45.0 | Closing card. | This uses past US data. It can't foresee a crash, and it isn't advice. |
| 1:50.6 |  | What it can do is show you how far to trust a number. |
| 1:54.2 |  | I'm Palash Jakhotia. Thanks for watching. |

## Before you record

- Play the video once in silence with this page open.
- Say "textbook model" and "learned pool" the same way each time.
- Do not add claims about returns. The results do not support any.
- To add the captions: `ffmpeg -i demo_raw.mp4 -i voice.m4a -i demo.srt -map 0:v -map 1:a -map 2:s -c:v copy -c:a aac -c:s mov_text demo_final.mp4`
