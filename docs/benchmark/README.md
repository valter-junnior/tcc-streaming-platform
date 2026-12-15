# Benchmark RTMP

A [campanha final de capacidade](runs/bench-capacity-20261215/) reúne 48 rodadas de uma única transmissão com 0, 300, 750 e 1.000 espectadores. Os arquivos incluem resultados por rodada, médias, desvios padrão e diferenças pareadas.

## Preparação da campanha de capacidade

Execute os comandos abaixo a partir da raiz do repositório. A checagem do ambiente e a geração da matriz são independentes da execução.

```bash
python3 app/benchmark/prepare-capacity.py
python3 app/benchmark/prepare-capacity.py --matrix --seed 20261215 --repeats 3
```

A matriz inclui **0, 300, 750 e 1.000 espectadores** nos quatro pipelines, com 48 rodadas em três blocos. Use `run-capacity.py --server nginx --transcoder ffmpeg --viewers 0` para a referência sem audiência. A live continua gerando as quatro variantes e o roteiro observa o avanço das playlists pelos arquivos locais. Leia a janela da medição e o estado dos publicadores em `scenario.json` e compare CPU e memória em `resources.ndjson`. As medições de entrega aos espectadores se aplicam aos patamares com audiência.

`run-capacity.py` prepara uma rodada local e usa o mesmo Compose da aplicação. Cada valor de `--viewers` corresponde à audiência simultânea de uma live. Para um piloto de integração, após reservar o ambiente, use `--viewers 2 --duration 30`. Em modo `calibration`, use 50 espectadores para reproduzir as três consultas a cada dois segundos. O novo gerador reutiliza conexões, portanto as medições são uma referência metodológica. Para playback, a cadência de consumo começa em seis segundos e deve ser verificada com os segmentos da variante de 720p no piloto.

Para incluir um navegador instrumentado por live no total de espectadores, passe `--playwright` com o nome do módulo instalado ou seu caminho absoluto. Use `--chrome` e `--hls-script` para apontar para os binários locais quando necessário. A instrumentação usa hls.js para medir primeiro quadro e buffering. As métricas de entrega por sessão vêm dos espectadores sintéticos.

Os registros locais ficam em `app/benchmark/results/bench-capacity-*/`. Consulte `progress.ndjson` para acompanhar a rodada. Depois da coleta, use `python3 app/benchmark/audit-capacity.py <rodada>/load` para confrontar o CSV de eventos com o resumo do gerador. Complete a auditoria do Compose, os publicadores e os recursos antes de publicar dados sanitizados.

O arquivo `scenario.json` registra o ID da imagem de mídia, os retornos dos comandos de versão e os recursos disponíveis no Docker. Também registra uma amostra final de bitrate por variante, calculada pela soma dos tamanhos dividida pela soma das durações anunciadas na playlist. A taxa em kbps abrange os dados do segmento HLS, incluindo áudio e encapsulamento. Compare as versões e as imagens entre rodadas e confira se as quatro variantes têm amostras antes de usar a métrica.

Depois de validar os pilotos, `run-capacity-matrix.py` calcula a cadência média da variante de 720p a partir de pelo menos cinco segmentos de cada perfil. A cadência é fixada para os três blocos e registrada em `cadences.csv`. A execução pode ser retomada usando o mesmo diretório após verificar a causa de uma interrupção. `summarize-capacity-matrix.py` consolida as 48 rodadas em CSVs, com médias e desvios padrão por tratamento e diferenças pareadas por bloco. Os arquivos locais de progresso permitem acompanhar o processo em segundo plano.

A [campanha histórica](runs/bench-full-20261118-195052/) contém 36 repetições de uma matriz fatorial com dois servidores RTMP (Nginx-RTMP e SRS), dois transcodificadores (FFmpeg e GStreamer) e três cargas (1, 10 e 50 viewers). Os dados públicos estão em [`results.csv`](runs/bench-full-20261118-195052/results.csv), [`results-aggregated.csv`](runs/bench-full-20261118-195052/results-aggregated.csv) e [`resultado.csv`](runs/bench-full-20261118-195052/resultado.csv). Os dados detalhados estão em [`requests-detail.csv`](runs/bench-full-20261118-195052/requests-detail.csv) e [`resource-samples.csv`](runs/bench-full-20261118-195052/resource-samples.csv). O [guia de reprodução](REPRODUCIBILITY.md) explica o procedimento, as métricas e as limitações.

## Reproduzir a campanha histórica

```bash
cd app
cp .env.example .env
# Defina senhas próprias em .env e mantenha esse arquivo fora do Git.
./benchmark/run-rtmp-benchmark.sh --mode full --duration 300 --viewers-list 1,10,50 --repeats 3 --aggregate
```

A matriz completa leva várias horas. Os arquivos detalhados são gravados em `app/benchmark/results/<run_id>/`, ignorado pelo Git. Depois de revisar e auditar uma nova execução, a opção `--publish` pode exportar os CSVs sanitizados para `docs/benchmark/runs/<run_id>/` sem sobrescrever as coletas anteriores. Confira os arquivos exportados antes de commitar.

Os viewers iniciam a carga em uma barreira compartilhada e requisitam em ciclos programados de dois segundos. O CSV público inclui `request_rate_per_second` e a janela de 300 segundos usada no cálculo. CPU e memória são do contêiner RTMP/transcodificador, não do host inteiro. `bitrate_kbps` estima uma variante HLS. Os campos legados `startup_hls_seconds` e `tempo_primeiro_segmento_s` contam ciclos de sondagem, enquanto `latencia_ponta_a_ponta_s` não mede a reprodução no player. A licença [CC BY 4.0](LICENSE-DATA.md) cobre os CSVs identificados, não o código nem a monografia.
