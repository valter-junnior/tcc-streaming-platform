# Dados complementares do FFmpeg

## Conferir a Tabela 12 e a seção 4.6

Em uma cópia do repositório, execute os comandos abaixo nesta pasta. Basta Python 3.9 ou superior, sem bibliotecas externas, Docker ou acesso aos vídeos.

```sh
python3 agrupar_minutos.py
python3 medir.py
```

O primeiro comando recalcula os 30 percentuais da Tabela 12. O segundo confere as durações das playlists e calcula as taxas de vídeo da seção 4.6.

### Entrega por minuto

[Contagens por ciclo](entrega-por-ciclo.csv) reúne 49 ciclos por rodada nas 18 rodadas com FFmpeg e audiência. O prazo do ciclo de índice 1 é 6,08 s. Cada ciclo seguinte acrescenta 6,08 s. O primeiro minuto contém nove prazos e os demais contêm dez cada. A taxa por minuto divide as entregas no prazo pelas esperadas. A tabela apresenta a média de três rodadas por configuração e audiência.

O programa confere as [90 linhas por rodada e minuto](entrega-ffmpeg-por-minuto.csv) e os totais de [results.csv](../results.csv). A opção facultativa `--events DIRETORIO` regenera as contagens por ciclo a partir dos eventos locais originais. Os registros individuais não fazem parte do repositório.

### Comparação com arquivo

Os [dados por segmento](verificacao-cadencia-imagens.csv) registram os primeiros 50 segmentos de 720p de cada imagem. A taxa de vídeo em kbps é a soma de `video_bytes` multiplicada por oito e dividida pela soma de `extinf_s` e por mil. O recorte final usa as posições 41 a 50. Os prazos existem apenas para os 49 ciclos programados. A diferença entre prazo e duração acumulada não mede a latência ao vivo.

As pastas [nginx](nginx/) e [srs](srs/) contêm as playlists completas, os comandos e trechos dos registros do x264. As playlists documentam as durações. Os arquivos de mídia não são distribuídos. A [medição com ffprobe](bitrate-ffprobe.csv) reúne as 32 amostras preservadas das transmissões originais. O [CSV da janela](bitrate-janela.csv) contém as estimativas por sequência distinta usadas na Tabela 6 e a taxa ponderada por downloads para comparação.

## Repetir a transcodificação opcionalmente

A verificação complementar usou uma entrada FLV de 306 segundos, sem servidores RTMP ou clientes. Para produzir novos segmentos, é preciso ter Docker, Bash e as imagens locais da coleta. O primeiro comando imprime o diretório de saída. Use esse caminho no segundo comando.

```sh
bash executar.sh
python3 medir.py --media /caminho/da/saida
```

A execução grava vídeos em uma nova pasta pessoal. Para comparar com a coleta original, confira os identificadores abaixo. A reconstrução das imagens com pacotes mais recentes pode alterar os resultados.

SHA-256 do FLV de entrada nesta verificação: 35ccd75efdf4386719414f2f08cce23ae7158ec671f0dfe886fc1a597e3500e0

- `tcc-capacity-rtmp-server-nginx:latest` — `sha256:f82dd8c48c0a8e7ef1f2cd58bc902253767c2d4d97feb861771edd193530f0e9`
- `tcc-capacity-rtmp-server-srs:latest` — `sha256:396c9e8e1a0d7b8b59e8cad55e703043fdf5783e44b3a9255aa8faeae30f1fba`
- `jrottenberg/ffmpeg:6.0-alpine` — `sha256:ea1e3fe129de112b890bcb08fc0795cec29d63cd3b194eb46a2e55adc785e274`
