# SmartScanner by Junior

**Scanner SDR multifaixas e multicanal para Debian 13 — v1.0.0**

Projeto de recepção passiva, descoberta de sinais e gravação de voz autorizada com interface web em português do Brasil. Desenvolvido para operar continuamente com receptores RTL-SDR independentes.

> Distribuição em código-fonte; não contém gravações reais, credenciais, binários ou árvores de código de terceiros. O instalador baixa dependências fixadas diretamente de seus autores. Leia as ressalvas de licenciamento antes de redistribuir motores compilados.

**[English documentation](README.en.md)** · [Guia de instalação](docs/INSTALACAO.md) · [Histórico](docs/CHANGELOG.md)

## Interface

[**Demonstração HTML da interface**](docs/telas/demo.html) — baixe o arquivo e abra no navegador. Usa os próprios componentes da v0.9.4 com dados sintéticos; não acessa rádio ou servidor. Inclui o painel multicanal e a lista de gravações com pesquisa. Áudios e alterações de configuração não estão disponíveis na demo. A interface atual permite cadastrar receptores, faixas, protocolos e permissões na mesma tela.

## Recursos

- AGC RF manual, nativo ou inteligente por janela, configurável por RTL; proteção de clipping e ajuste conservador de ganho.
- AFC individual para canais estreitos, classificação FM/digital reforçada, prevenção de candidatos duplicados e ganho de áudio digital por protocolo.
- Um ou mais RTL-SDR identificados por serial único; múltiplas faixas, ganho, PPM e SNR configuráveis por receptor.
- Janelas de aproximadamente 2 MHz, aquisição IQ de 2,4 MS/s e análise espectral.
- Modo clássico ou multicanal beta: até quatro portadoras por RTL, até 16 no conjunto; DMR com slots 1 e 2 separados.
- FM estreita, DMR, P25 Phase 1 e 2, NXDN e TETRA, conforme o motor externo e o sinal recebido.
- Distingue candidatos RF de voz válida; hold de 15 s após a última voz; bloqueio de gravação contínua de 180 s, configurável.
- WAV, SQLite, busca por frequência, paginação de 50 ligações, retenção de 100 gravações por frequência agrupada; descarte de novas gravações inferiores a 2 s.
- Metadados TG/GSSI, CC, NAC, RAN, ID de origem, slot, CTCSS/DCS quando disponíveis; cadastro de nomes de frequência e TG.
- Painel administrativo: inventário USB, adição/remoção de RTLs, protocolos e consentimento de gravação por faixa e perfil ouvinte de consulta; contas geridas por SSH; atualização manual ou em tempo real.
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
git clone --branch v1.0.0 --depth 1 https://github.com/py2pe/SmartScanner.git
cd SmartScanner
sudo bash install.sh --jobs 1
sudo systemctl enable --now sdr-smartscanner
```

O instalador compila o DSD-neo e a ponte local, instala dependências, roda testes e solicita senha admin. O serviço fica parado até a inicialização explícita; o instalador lista os RTLs detectados e inicia sem receptores cadastrados. Após iniciar, o administrador configura os RTLs, faixas, protocolos e gravação na mesma tela web. Não sobrescreve instalações existentes. Abra a URL informada pelo instalador em outro computador da LAN, entre como admin e clique em **Adicionar receptor USB**. Por padrão, o instalador escolhe um IPv4 privado inequívoco, ou localhost se não conseguir. Não redirecione a porta para a internet: HTTP Basic não cifra as credenciais. Veja o [guia completo](docs/INSTALACAO.md).

## Comece aqui

- [Instalação limpa e configuração de receptores](docs/INSTALACAO.md)
- [Atualização de instalações anteriores](docs/ATUALIZACAO.md)
- [Validação e limites conhecidos](docs/VALIDACAO.md)
- [Arquitetura, limites e teste multicanal](docs/ARQUITETURA.md)
- [Operação e manutenção](docs/OPERACAO.md)
- [Dependências, créditos e revisão de licenças](docs/LICENCAS.md)

## Estado da versão

A v1.0.0 consolida a RC3 aprovada pelo autor em 29/12/2026: 118 testes de aplicação + 3 de recuperação, atualização e instalação limpa em Debian 13.8 amd64/VirtualBox, detecção de RTL-SDR Blog V4, acesso pela LAN, configuração de várias faixas e gravação FM, DMR e TETRA em RF autorizado. O ensaio offline executou quatro decodificadores DMR reais com IQ sintético, 4/4 com WAV válido. O multicanal conserva a indicação beta: quatro canais RF simultaneamente gravando, P25 Phase 2 em RF, estabilidade longa e múltiplos USB físicos em paralelo ainda não foram integralmente homologados nesta versão. Veja [validação](docs/VALIDACAO.md).

Veja [histórico de versões](docs/CHANGELOG.md) e [configuração do AGC](docs/OPERACAO.md#ganho-rf-e-afc). O ganho manual continua como padrão.

## Licença

O código próprio do SmartScanner é disponibilizado sob **GPL-3.0-or-later**. Consulte [LICENSE](LICENSE) e [créditos e licenças de terceiros](docs/LICENCAS.md).

## Uso responsável

Somente recepção e gravação de sinais que o operador esteja autorizado a monitorar. Não inclui chaves, quebra de criptografia nem autorização para interceptar ou divulgar comunicações de terceiros. As gravações ficam no servidor do operador, não neste repositório.

**SmartScanner by Junior** — projeto independente. DSD-neo e os demais componentes mantêm seus respectivos autores e termos.
