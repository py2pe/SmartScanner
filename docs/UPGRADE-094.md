> Guia histórico exclusivo da v0.9.4. Para v1.0.0, consulte [atualização](ATUALIZACAO.md).

# SmartScanner by Junior v0.9.4 beta — atualização isolada do DSD-NEO

Requer instalação funcional v0.9.3 em Debian 13 amd64. Não é um instalador
do zero. Não modifica configuração de RF, faixas, contas, banco ou gravações.
Preserva retenção de 100 gravações, duração mínima 2 s, AFC, AGC, proteção de
portadoras, watchdog e modo multicanal.

## Motor

- DSD-neo: [5a241e3](https://github.com/arancormonk/dsd-neo/commit/5a241e390fb2e5828be04a3068a80881580c1422).
- MBElib-neo 2.6.16: revisão 4fd42bd0fe379c4cbef8ab7b5a8b6a06c5e11385.
- PFFFT e dependência TETRA fixados por hashes oficiais a partir dos pins
  upstream. O checkout do DSD-neo é verificado pelo SHA Git completo.
- Mantém os formatos SS1 e SS2 da ponte anterior, inclusive restrição
  a voz admitida e em claro. Sem alteração de tratamento dos slots TETRA,
  sem suporte novo a chaves ou scrambler.
- Os motores e bibliotecas anteriores ficam intocados em decoder/.
  O novo prefixo é decoder-v094-5a241e3/. Não usa ldconfig nem substitui
  bibliotecas globais. O novo app seleciona o prefixo por decoder-current.

## Instalação

Na raiz deste checkout do GitHub, execute como root:

    sudo bash app/upgrade.sh

Precisa de acesso ao GitHub/codeload para compilar. O serviço continua rodando
durante os downloads e a compilação (2 jobs, prioridade reduzida; pode demorar
e ainda consumir CPU e memória). Se faltar dependência, instale apenas as
necessárias. Lista de dependências de compilação já usadas no projeto:

    apt-get install --no-install-recommends git curl ca-certificates build-essential cmake ninja-build pkg-config binutils librtlsdr-dev libusb-1.0-0-dev libssl-dev libsndfile1-dev libpulse-dev libncurses-dev libairspy-dev libsoapysdr-dev libcodec2-dev libcurl4-openssl-dev libexpat1-dev

O script não executa apt automaticamente. Para separar a compilação da troca,
rode primeiro bash build_decoder.sh; ela é reutilizada no upgrade após checagem.
Para reduzir a carga ainda mais: JOBS=1 bash build_decoder.sh.

O upgrade valida a configuração e roda testes Python. Depois para o serviço
temporariamente para o teste de quatro portadoras DMR sintéticas (15 s) com
DSD-neo real e a ponte SS2. Não usa USB nem banco de produção nesse teste;
usa a fixture de IQ que já existia em decoder-src/dsd-neo. Só troca os
arquivos depois de passar. Se o teste falhar, reinicia a aplicação anterior.
A aplicação anterior é preservada em app-backup-DATA-HORA. O script verifica
o estado systemd após 15 s; isso não comprova qualidade RF. Atualize o
navegador com Ctrl+F5.

## Conferência e retorno

    sudo bash app/switch_decoder.sh status
    systemctl status sdr-smartscanner --no-pager -l
    journalctl -u sdr-smartscanner -n 60 --no-pager
    /opt/sdr-smartscanner/decoder-current/bin/dsd-neo -h

Para voltar imediatamente ao motor antigo, sem alterar a v0.9.4 do app:

    sudo bash app/switch_decoder.sh legacy

Para reativar o novo motor após o retorno:

    sudo bash app/switch_decoder.sh new

A seleção dos motores reinicia o serviço. Não apaga gravações antigas, nem
aplica mudanças a arquivos de configuração. Em caso de falha, envie a saída
completa do comando. Não remova backups ou prefixos de motor durante os testes.

## Validação

89 testes Python passaram na preparação do pacote; a aplicação da ponte foi
verificada contra os dois arquivos fonte da revisão nova. A compilação C/C++
integral não foi executada no ambiente de preparação: será feita no servidor,
com verificação de bibliotecas, executáveis, e teste DMR de quatro canais.
USB, TETRA, NXDN, P25, FM e dois slots DMR simultâneos não foram testados
com o novo binário nesta etapa. Compare com o motor anterior por 24 horas.

Use somente para sinais próprios, de laboratório ou cuja recepção e gravação
sejam permitidas.
