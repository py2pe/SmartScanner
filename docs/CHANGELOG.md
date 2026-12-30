# Histórico de versões

## v1.0.0 — 29/12/2026

Primeira versão final pública, baseada na RC3 aprovada após instalação limpa e atualização no Debian 13.8.

- Detecta IPv4 privado da LAN e dispositivos USB; cadastro inicial inteiramente pela web.
- Um ou vários RTL-SDR com seriais exclusivos, múltiplas faixas não contíguas e protocolos independentes.
- Varredura e gravação autorizada configuradas conjuntamente por faixa; consentimento explícito e preservação de autorizações legadas restritas.
- Adição e remoção de receptores USB, reinício controlado e edição de faixas com indicação da faixa ativa.
- Motor 5a241e3, AGC/AFC, modo clássico e multicanal beta preservados.
- 118 testes de aplicação e 3 de recuperação; quatro canais DMR offline com áudio válido. Testes RF FM, DMR e TETRA aprovados pelo autor.
- Documentação PT/EN, instalação limpa e caminho de atualização com backup. Sem binários de terceiros.
- Limites e evidências em [VALIDACAO.md](VALIDACAO.md).

## v0.9.4 — 25/12/2026

- DSD-neo fixado em 5a241e3; MBElib-neo 2.6.16. Ponte SS1/SS2 preservada.
- Instalação limpa a partir de fontes upstream e testes offline; sem binários incluídos.
- Atualização incremental preserva motor anterior; quatro canais DMR offline passaram no servidor.

## v0.9.3 — 24/12/2026

- Descarte de novas gravações com menos de 2 s; retenção de 100 por frequência.


## v0.9.2 — 18/12/2026

- Ganho RF manual, AGC nativo e AGC inteligente por janela em modo multicanal.
- Limites de ganho configuráveis; proteção de clipping; indicador no painel.
- 83 testes automatizados e 27 cenários FM/digital offline aprovados.
- Relato de campo posterior: melhora em P25 anteriormente classificado como FM e em recepção NXDN fraca. Não é certificação de desempenho nem garantia em outros locais.

## v0.9.1 — 18/12/2026

- Reserva de canais por janela, com tolerância de 10 kHz para TETRA e 3 kHz para demais protocolos, reduz duplicatas.

## v0.9.0 — 18/12/2026

- AFC por canal em multicanal e classificação FM/digital reforçada.

## v0.8.2 — 17/12/2026

- Ajuste de ganho de áudio digital por protocolo.

## v0.8.1 — 17/12/2026

- Painel multicanal com quatro posições por receptor e slots separados.

