# cell-edge-inference

How slow does an LLM at the network edge get when the cellular link is bad?

I ran a full 5G network in software on one laptop, put Ollama behind it, and sent 5,020 streaming requests through it at different levels of packet loss and delay. This repo has the testbed, the measurement code, and every raw request.

![p95 time to first token against packet loss, for three model sizes and two prompt lengths](results/loss_vs_p95_ttft.png)

## What I found

1. The 5G path adds 50 to 65 ms to time to first token (TTFT). A 0.5B model and a 3B model pay the same.
2. Packet loss arrives as a step. At 5% loss each way, the slowest 5% of requests wait about 1.1 s for a first token on every model, while the median barely moves.
3. The step is one lost TCP handshake packet. Linux waits one second before it resends a SYN. At 5% loss, all 32 requests slower than 900 ms spent at least a second inside `connect()`, 29 of them about 1.04 s.
4. Bigger models do not suffer more. At 20% loss the smallest model had the worst tail, and the confidence intervals overlap.
5. Requests wait, and almost never fail. One request out of 5,020 timed out.

On a lossy link, keeping the connection open helps more than picking a smaller model.

## The testbed

```mermaid
flowchart LR
  subgraph ns["UE network namespace"]
    C["measure.py<br/>streaming client"] --> N["netem<br/>loss and delay,<br/>both directions"]
    N --> UE["srsUE"]
  end
  UE <-->|"ZeroMQ<br/>baseband samples"| G["srsRAN gNB"]
  G --> U["Open5GS core<br/>(UPF)"]
  U --> O["Ollama<br/>Qwen2.5 on GPU"]
```

There is no radio hardware. srsUE and the gNB trade baseband samples over ZeroMQ. The client runs inside the UE's network namespace, so every packet goes through the gNB and the core before it reaches Ollama.

| Part | What I used |
|---|---|
| Core | Open5GS 2.8.0 |
| Base station | srsRAN Project 25.10, 20 MHz FDD cell on band 3 |
| UE | srsUE from srsRAN 4G 25.10 |
| Radio link | ZeroMQ at 23.04 MS/s |
| Inference | Ollama 0.34.1 with Qwen2.5 at 0.5B, 1.5B and 3B |
| Impairment | `tc netem` on the UE tunnel, plus an IFB device for downlink |
| Machine | i7-13700HX, RTX 4060 Laptop (8 GB), WSL2 with Ubuntu 24.04 |

A software radio can run slower than real time, and that would inflate every number. I log the ratio of simulated time to wall-clock time once a second. It was 0.927 for the reported run.

## Where the second goes

```mermaid
sequenceDiagram
  participant C as Client (UE)
  participant S as Ollama (edge)
  C-xS: SYN (lost)
  Note over C: Linux waits 1 s
  C->>S: SYN (retry)
  S->>C: SYN-ACK
  C->>S: request
  S->>C: first token
```

Each request opens a new TCP connection. If the first packet is lost, the client sits for a full second before it tries again. Model size and prompt length have no effect on that wait.

![cumulative distribution of time to first token at four loss levels](results/ttft_distribution.png)

Loss leaves most requests alone and pushes a growing share past the one second line.

## Cost of the 5G path

Median TTFT for the same request sent over loopback and through the 5G path, with no impairment:

| Model | Prompt | Loopback | 5G path | Difference |
|---|---|---|---|---|
| 0.5B | short | 19.0 ms | 70.2 ms | +51.2 ms |
| 1.5B | short | 23.9 ms | 73.9 ms | +50.0 ms |
| 3B | short | 29.1 ms | 82.6 ms | +53.5 ms |
| 0.5B | long | 34.3 ms | 98.3 ms | +64.0 ms |
| 1.5B | long | 70.7 ms | 135.7 ms | +65.0 ms |
| 3B | long | 122.2 ms | 181.4 ms | +59.2 ms |

A TCP connect through the path takes 29 ms (median), which is one round trip. So the difference is two round trips: one for the handshake and one for the request and first token. Added delay behaves the same way. At 200 ms each way, p95 TTFT is about 890 ms.

![p95 time to first token against added delay](results/delay_vs_p95_ttft.png)

## The sweep

107 conditions, 50 measured requests each, in random order:

- packet loss of 0, 0.5, 1, 2, 5, 10 and 20% each way
- added delay of 20, 50, 100 and 200 ms each way
- four loss and delay combinations
- three model sizes and two prompt lengths (10 words and 382 words)
- six loopback runs with the network path removed

Every tenth condition re-runs an unimpaired baseline to catch drift. The run took 2.3 hours.

```
[1/107] c000 ran qwen2.5:0.5b short loss=0 delay=0
[2/107] c001 ran qwen2.5:3b short loss=0.5 delay=0
[3/107] c002 ran qwen2.5:3b short loss=0 delay=50
[4/107] c003 ran qwen2.5:3b short loss=0 delay=0
[5/107] c004 ran qwen2.5:3b long loss=2 delay=0
[6/107] c005 loopback qwen2.5:3b long loss=0 delay=0
...
[107/107] c106 ran qwen2.5:0.5b short loss=0 delay=0
```

Each request is one row in [`data/m6-sweep/requests.csv`](data/m6-sweep/requests.csv) with its condition, TTFT, total time, connect time and token count.

## Run it

I ran everything on Ubuntu 24.04 under WSL2 with an NVIDIA GPU.

```sh
infra/install.sh          # Open5GS, srsRAN gNB, srsUE
infra/core.sh             # configure the core and add a test subscriber
infra/ollama.sh           # Ollama and the three Qwen2.5 models
infra/ran.sh start        # start the UE and gNB, wait for attach

experiments/baseline.sh   # 100 unimpaired requests
python3 experiments/sweep.py --run-id my-sweep
```

To rebuild the charts from the data in this repo you only need Python and matplotlib:

```sh
python3 analysis/plots.py
```

## What is in the repo

| Path | Contents |
|---|---|
| `infra/` | install and bring-up scripts, gNB and UE configs, radio speed checks |
| `harness/` | the streaming client, the netem controller, the system sampler |
| `experiments/` | the sweep runner, baseline and impairment checks, prompts |
| `analysis/` | summary and chart scripts |
| `data/` | raw per-request data for every run |
| `results/` | charts and the per-condition summary |

## Limits

- ZeroMQ is a cable. There is no fading or interference, and loss is injected at the IP layer.
- Loss is independent per packet. Real radio loss comes in bursts.
- The simulated radio ran at 0.927 of real time, so radio latency reads about 8% high.
- 50 requests per condition leaves p95 noisy. The charts show 95% bootstrap intervals.
- A client that keeps its connection open would not pay the handshake cost at all.
