# Resultados da campanha de capacidade

Os resultados correspondem aos patamares ensaiados no host local. CPU e memória cobrem o contêiner de mídia.
As médias de entrega usam os espectadores sintéticos. Os dados de reprodução no navegador constam no CSV por rodada.

| Servidor | Transcodificador | Espectadores | Rodadas que cumpriram o critério | Inconclusivas | CPU média (%) | Memória média (MiB) | Segmentos no prazo (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| nginx | ffmpeg | 0 | 3/3 | 0 | 238,38 | 1746,46 | — |
| nginx | ffmpeg | 300 | 2/3 | 0 | 318,95 | 1769,84 | 99,05 |
| nginx | ffmpeg | 750 | 0/3 | 0 | 238,07 | 1821,30 | 35,38 |
| nginx | ffmpeg | 1000 | 0/3 | 0 | 333,46 | 1759,29 | 10,40 |
| nginx | gstreamer | 0 | 3/3 | 0 | 362,70 | 644,92 | — |
| nginx | gstreamer | 300 | 0/3 | 0 | 443,13 | 726,60 | 41,20 |
| nginx | gstreamer | 750 | 0/3 | 0 | 346,81 | 655,16 | 1,56 |
| nginx | gstreamer | 1000 | 0/3 | 0 | 287,97 | 686,36 | 1,44 |
| srs | ffmpeg | 0 | 3/3 | 0 | 252,92 | 1717,61 | — |
| srs | ffmpeg | 300 | 3/3 | 0 | 331,28 | 1748,24 | 100,00 |
| srs | ffmpeg | 750 | 0/3 | 0 | 500,78 | 1739,24 | 55,50 |
| srs | ffmpeg | 1000 | 0/3 | 0 | 448,27 | 1755,18 | 30,88 |
| srs | gstreamer | 0 | 3/3 | 0 | 344,02 | 638,38 | — |
| srs | gstreamer | 300 | 0/3 | 0 | 445,99 | 701,33 | 63,35 |
| srs | gstreamer | 750 | 0/3 | 0 | 463,58 | 694,01 | 16,43 |
| srs | gstreamer | 1000 | 0/3 | 0 | 414,44 | 690,87 | 6,14 |

A linha sem espectadores mede a produção HLS, com todas as publicações ativas e avanço das playlists.
O percentual de entrega no prazo se aplica às rodadas com audiência.

As comparações pareadas por bloco estão em [results-paired.csv](results-paired.csv).
As médias e os desvios padrão por tratamento estão em [results-aggregated.csv](results-aggregated.csv).
