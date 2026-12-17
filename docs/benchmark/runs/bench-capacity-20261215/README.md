# Campanha de capacidade de 15 de dezembro de 2026

O experimento avaliou uma transmissão ativa por rodada. O delineamento cruzou Nginx-RTMP e SRS, FFmpeg e GStreamer e cargas de 0, 300, 750 e 1.000 espectadores. A ordem foi sorteada em três blocos com a semente `20261215`, totalizando 48 rodadas de 300 segundos. A fonte sintética foi de 720p a 30 quadros/s e as quatro variantes HLS permaneceram ativas. A audiência requisitou a variante de 720p. Cada carga positiva incluiu um navegador instrumentado e os demais espectadores foram clientes sintéticos. O gerador e a plataforma compartilharam o host. O Docker Desktop expôs 12 CPUs lógicas e 5,58 GiB de memória.

A referência sem audiência verificou a continuidade da publicação, o avanço das quatro playlists e o contador de reinícios. Nas cargas positivas, o critério adotado exigiu pelo menos 99% dos segmentos esperados entregues completos no prazo pelo gerador, publicação ativa e zero reinícios do contêiner de mídia. A cadência foi estimada no piloto e fixada por perfil. O percentual do contêiner pode exceder 100% pelo uso de múltiplos núcleos. Os tempos de primeiro quadro e buffering provêm do navegador instrumentado, e o p95 de download retrata requisições bem-sucedidas.

- [Matriz sorteada](matrix.csv) e [cadências](cadences.csv).
- [Proveniência da execução](execution-provenance.json), com a revisão de base e os hashes dos scripts efetivamente executados. O código do benchmark estava no checkout local durante a coleta e foi publicado junto aos dados.
- [Resultados por rodada](results.csv), com versões, identificadores de imagens e recursos do Docker.
- [Verificação complementar do FFmpeg](verificacao-ffmpeg/), com scripts e dados para recalcular a Tabela 12 e conferir a seção 4.6.
- [Observações dos clientes](client-observations.csv) nas 36 rodadas com audiência. Use `runId` para cruzar os arquivos. A taxa de falhas por tratamento é a soma de `requestErrors` dividida pela soma de `requests`. As contagens incluem novas tentativas dos clientes sintéticos e excluem o navegador. `playlistTimeouts` conta consultas à playlist que excederam o tempo limite.
- [Médias e desvios padrão](results-aggregated.csv) e [contrastes pareados por bloco](results-paired.csv).
- [Síntese dos resultados](summary.md).

Células vazias indicam métricas que não se aplicam ou estão indisponíveis. O desenho usa três repetições independentes por cenário e a análise é descritiva. Cada configuração representa seu pipeline completo, incluindo versões e parâmetros de codificação. O [guia do benchmark](../../README.md) descreve os scripts da campanha.

Nas 36 rodadas com audiência, o total de clientes sintéticos iniciados antes da janela (`syntheticStartedOnTime`) e o pico de sessões concorrentes (`syntheticPeakActive`) foram iguais à audiência menos um. O navegador completou a carga. A coluna `browserFatalError` fica vazia quando o HLS.js não registrou erro fatal. As seis ocorrências foram com 1.000 espectadores e estão incluídas nas medianas de espera.

Para reproduzir a análise de sensibilidade, compare `100 × on_time_segments` com `limiar × expected_segments` em cada rodada com audiência de `results.csv`. Exija também publicação ativa e zero reinícios. Entre 95%, 98%, 99% e 100%, só mudou a classificação de uma rodada do Nginx com FFmpeg com 300 espectadores, que passou apenas a 95%. A meta principal continua em 99%.

Licença dos dados: [CC BY 4.0](../../LICENSE-DATA.md).

### Vazão e CPU do gerador

O [CSV de vazão](throughput.csv) contém uma linha por rodada com audiência. O identificador `runId` permite conferir os totais com os demais arquivos. As métricas excluem o navegador, exceto `first_frame_ms`.

- `demand_est_mbps` estima a demanda contínua pela amostra final de 720p em kbps multiplicada por `viewers - 1` e dividida por 1.000. A amostra não representa necessariamente toda a janela.
- `received_bytes` soma os corpos recebidos pelos clientes sintéticos, incluindo playlists e respostas parciais. `ontime_bytes` soma somente os bytes de eventos de segmento bem-sucedidos com confirmação de entrega no prazo para o mesmo cliente e sequência na rodada. As vazões em Mbps são os respectivos totais multiplicados por oito e divididos por 300.000.000.
- `generator_cpu_s` soma o tempo de CPU de usuário e sistema do processo Node.js desde o início do aquecimento até a coleta do resumo. Não mede o uso total do computador. `event_loop_p99_ms` registra o percentil 99 do atraso do laço de eventos em milissegundos.

A vazão útil do SRS com GStreamer a 300 espectadores variou de 408,4 a 772,1 Mbps. As médias por tratamento não estabelecem um limite fixo de rede. Os registros brutos locais de eventos não estão incluídos no repositório.
