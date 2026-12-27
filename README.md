# SmartScanner by Junior

**Scanner SDR multicanal para Linux — v0.9.4 beta**

Projeto de recepção passiva, descoberta de sinais e gravação de voz autorizada com interface web em português do Brasil. Desenvolvido para operar continuamente com receptores RTL-SDR independentes.

> Distribuição em código-fonte; não contém gravações reais, credenciais, binários ou árvores de código de terceiros. O instalador baixa dependências fixadas diretamente de seus autores. Leia as ressalvas de licenciamento antes de redistribuir motores compilados.

## Interface

[**Demonstração HTML da interface**](docs/telas/demo.html) — baixe o arquivo e abra no navegador. Usa os próprios componentes da v0.9.4 com dados sintéticos; não acessa rádio ou servidor. Inclui o painel multicanal e a lista de gravações com pesquisa. Áudios e alterações de configuração não estão disponíveis na demo. Capturas PNG/JPEG serão adicionadas após renderização em navegador compatível.

## Recursos

- AGC RF manual, nativo ou inteligente por janela, configurável por RTL; proteção de clipping e ajuste conservador de ganho.
- AFC individual para canais estreitos, classificação FM/digital reforçada, prevenção de candidatos duplicados e ganho de áudio digital por protocolo.
- Quatro RTL-SDR identificados por serial; faixas, ganho, PPM e SNR configuráveis.
- Janelas de aproximadamente 2 MHz, aquisição IQ de 2,4 MS/s e análise espectral.
- Modo clássico ou multicanal beta: até quatro portadoras por RTL, até 16 no conjunto; DMR com slots 1 e 2 separados.
- FM estreita, DMR, P25 Phase 1 e 2, NXDN e TETRA, conforme o motor externo e o sinal recebido.
- Distingue candidatos RF de voz válida; hold de 15 s após a última voz; bloqueio de gravação contínua de 180 s, configurável.
- WAV, SQLite, busca por frequência, paginação de 50 ligações, retenção de 100 gravações por frequência agrupada; descarte de novas gravações inferiores a 2 s.
- Metadados TG/GSSI, CC, NAC, RAN, ID de origem, slot, CTCSS/DCS quando disponíveis; cadastro de nomes de frequência e TG.
- Painel administrativo e perfil ouvinte de consulta; contas geridas por SSH; atualização manual ou em tempo real.
- Recuperação de falhas IQ por watchdog USB identificado pelo serial.

## Como funciona

```mermaid
flowchart LR
  A[RTL-SDR / IQ] --> B[FFT e detecção RF]
  B --> C[Seleção de candidatos autorizados]
  C --> D[Canalização / até 4 por RTL]
  D --> E[Decodificador externo]
  E --> F[Validação de voz]
  F --> G[WAV + SQLite]
  G --> H[Interface web]
```

Cada RTL captura uma janela de RF por vez. Enquanto houver canais ativos, permanece nessa janela; outros segmentos da faixa podem perder chamadas. O multicanal não captura simultaneamente todas as faixas.

## Instalação rápida — servidor Debian 13 amd64 novo

```bash
sudo apt update
sudo apt install -y git
git clone https://github.com/py2pe/SmartScanner.git
cd SmartScanner
sudo bash install.sh
```

O instalador compila o DSD-neo e a ponte local, instala dependências, roda testes e solicita senha admin. O serviço fica parado até configurar os RTLs e as autorizações. Não sobrescreve instalações existentes. Veja o [guia completo](docs/INSTALACAO.md).

## Comece aqui

- [Instalação, configuração e demonstração sem hardware](docs/INSTALACAO.md)
- [Arquitetura, limites e teste multicanal](docs/ARQUITETURA.md)
- [Operação e manutenção](docs/OPERACAO.md)
- [Dependências, créditos e revisão de licenças](docs/LICENCAS.md)

## Estado da versão

A atualização v0.9.4 foi validada no servidor com 89 testes automatizados e quatro portadoras DMR sintéticas em paralelo, sem atraso observado, com o DSD-neo atualizado. O instalador limpo é novo e precisa ser validado em Debian 13 limpo. Na v0.9.2, o operador relatou melhora na identificação de P25 e na decodificação de NXDN fraco com AGC inteligente, e operação satisfatória no servidor. FM, DMR, P25 Phase 1, NXDN e TETRA têm relatos de recepção real; P25 Phase 2 ainda requer validação RF completa. O limite de 16 portadoras é de projeto, não garantia de capacidade em qualquer ambiente. A interface mantém a indicação beta.

Veja [histórico de versões](docs/CHANGELOG.md) e [configuração do AGC](docs/OPERACAO.md#ganho-rf-e-afc). O ganho manual continua como padrão.

## Licença

O código próprio do SmartScanner é disponibilizado sob **GPL-3.0-or-later**. Consulte [LICENSE](LICENSE) e [créditos e licenças de terceiros](docs/LICENCAS.md).

## Uso responsável

Somente recepção e gravação de sinais que o operador esteja autorizado a monitorar. Não inclui chaves, quebra de criptografia nem autorização para interceptar ou divulgar comunicações de terceiros. As gravações ficam no servidor do operador, não neste repositório.

**SmartScanner by Junior** — projeto independente. DSD-neo e os demais componentes mantêm seus respectivos autores e termos.
