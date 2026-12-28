# Design: one model, two machines

## The problem

A 122B model, compressed to about 4 bits per number, is a 72 to 75 GB file. The graphics card holds 12 GB and the desktop has 30 GB of RAM. The server has 128 GB of RAM, but its processors are from 2013 and it has other services to run.

## The split

A mixture-of-experts model has two very different kinds of parts:

| Part | Size | How often it is used | Where it goes |
|---|---|---|---|
| Attention and conversation memory | a few GB | all of it, for every token | graphics card |
| Experts | about 70 GB | only a small share per token | server RAM |

llama.cpp can do this with its RPC backend. A small worker on the server holds the experts and computes with them, so the experts never travel over the network after loading. Only small intermediate results do.

```
llama-server -m MODEL.gguf --rpc SERVER:50052 -ngl 99 \
  -dev CUDA0,RPC0 -ts 1,0 \
  -ot "exps=RPC0[SERVER:50052]" \
  -c 65536 -np 1 --cache-ram 0 --jinja --fit off
```

- `-ts 1,0` puts every layer on the card.
- `-ot "exps=..."` then moves only the experts to the server.
- `--cache-ram 0` stops the desktop from keeping old conversations in its own RAM, which had grown to 8 GB.

## Why this split

Measured on Qwen3.6-35B with a short conversation:

| Layout | Tokens per second |
|---|---|
| Server alone | 15.6 |
| Whole layers divided between the machines (40/60) | 20.1 |
| **Everything on the card except the experts** | **25.1** |
| Same, plus the experts of 13 of 40 layers on the card | 31.9 |

The gap grows with the conversation. At 6,000 tokens the server alone fell to 11.6, while the expert split stayed at 24.4.

## Two layouts

The desktop is also a gaming PC, and games come first. The rule is that at least 1 GB of the card stays free while playing.

| | Full card | Gaming |
|---|---|---|
| When | nights | days and evenings |
| How | experts on the server | same, plus 17 whole layers on the server |
| Card memory used by Ornith-1.5-122B | 7.7 GB | 5.5 GB |
| Writing speed | about 10 tokens/s | 7.4 at the start, 3.8 at 35,000 tokens |
| Lowest free card memory with a game running | not used with games | 1.3 GB (26-minute session) |

The first gaming layout moved 14 layers. It dropped to 0.7 GB free in a crowded area of the game, which broke the rule, so it became 17.

In the gaming layout the model slows down as the conversation grows. The likely cause is that the attention of those 17 layers runs on the server's processors, and attention gets more expensive with length. The full-card layout was still at about 10 tokens per second at the end of a 7.6-hour run. Long jobs therefore belong at night.

Changing the layout means loading the model again. That takes about 12 minutes, because about 70 GB has to cross a 1 Gb network.

## Safety

- **The RPC worker has no password.** llama.cpp itself calls this part a proof of concept, fragile and insecure. It only runs during use, and a firewall rule accepts connections from the desktop alone. The rule is created and removed together with the worker.
- **One user at a time.** Every job takes a lock before touching the hardware.
- **Games win.** A job won't start while the game is running. In the gaming layout, the model shuts down if the card is nearly full. In the full-card layout it is set to shut down as soon as the game starts. Neither shutdown has been triggered by a real game yet.
- **Code written by a model runs in a sandbox** with no access to the home folder.
- **The server's other services keep their share.** The AI container has a fixed memory limit.

## An idea that did not pay off

The most-used experts could be cached on the graphics card. Replaying recorded expert use from the 122B model predicted a gain of at most 4.8 % with 4 GB of cache. The bar set beforehand was 25 %, so it was not built. The eight experts needed at a time were almost never all in the cache, so nearly every layer still needed a trip to the server. Even a trip for a single expert costs about half as much as a full one.
