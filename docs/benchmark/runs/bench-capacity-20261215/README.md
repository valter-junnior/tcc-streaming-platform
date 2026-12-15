# Campanha de capacidade de 15 de dezembro de 2026

O experimento avaliou uma transmissão ativa por rodada. O delineamento cruzou Nginx-RTMP e SRS, FFmpeg e GStreamer e cargas de 0, 300, 750 e 1.000 espectadores. A ordem foi sorteada em três blocos com a semente `20261215`, totalizando 48 rodadas de 300 segundos. A fonte sintética foi de 720p a 30 quadros/s e as quatro variantes HLS permaneceram ativas. A audiência requisitou a variante de 720p. Cada carga positiva incluiu um navegador instrumentado e os demais espectadores foram clientes sintéticos. O gerador e a plataforma compartilharam o host. O Docker Desktop expôs 12 CPUs lógicas e 5,58 GiB de memória.

A referência sem audiência verificou a continuidade da publicação, o avanço das quatro playlists e o contador de reinícios. Nas cargas positivas, o critério adotado exigiu pelo menos 99% dos segmentos esperados entregues completos no prazo pelo gerador, publicação ativa e zero reinícios do contêiner de mídia. A cadência foi estimada no piloto e fixada por perfil. O percentual do contêiner pode exceder 100% pelo uso de múltiplos núcleos. Os tempos de primeiro quadro e buffering provêm do navegador instrumentado, e o p95 de download retrata requisições bem-sucedidas.

- [Matriz sorteada](matrix.csv) e [cadências](cadences.csv).
- [Proveniência da execução](execution-provenance.json), com a revisão de base e os hashes dos scripts efetivamente executados. O código do benchmark estava no checkout local durante a coleta e foi publicado junto aos dados.
- [Resultados por rodada](results.csv), com versões, identificadores de imagens e recursos do Docker.
- [Médias e desvios padrão](results-aggregated.csv) e [contrastes pareados por bloco](results-paired.csv).
- [Síntese dos resultados](summary.md).

Células vazias indicam métricas que não se aplicam ou estão indisponíveis. O desenho usa três repetições independentes por cenário e a análise é descritiva. Cada configuração representa seu pipeline completo, incluindo versões e parâmetros de codificação. O [guia do benchmark](../../README.md) descreve os scripts da campanha.

Licença dos dados: [CC BY 4.0](../../LICENSE-DATA.md).
