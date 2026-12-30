# SmartScanner by Junior v1.0.0 — multifaixas e multicanal
Motor DSD-neo fixado na revisão homologada 5a241e3; configuração por faixa e receptor. O ganho manual continua padrão para instalações sem seleção de modo. Os modos automáticos exigem multicanal.

## Distribuição
Este repositório contém a aplicação v1.0.0 e receitas de build local, sem árvores ou binários de terceiros. Veja [instalação](INSTALACAO.md).

## Teste offline antes de ativar
O teste lê o fixture DMR sintético do código-fonte local do DSD-neo e combina quatro portadoras por janela virtual. Usa DSD-neo-smartscanner-meta de verdade, a ponte de áudio, o canalizador da nova versão e WAVs em diretório isolado. Não abre receptores nem toca no banco de produção. O modo clássico deve permanecer ativo. Para testar sem concorrência da produção (há breve interrupção), como root:
```bash
(
    systemctl stop sdr-smartscanner || exit 1
    trap 'systemctl start sdr-smartscanner' EXIT
    /opt/sdr-smartscanner/venv/bin/python /opt/sdr-smartscanner/app/teste_multicanal.py --groups 1
)
```
Se apresentar 4/4 canais com áudio válido, repetir com --groups 4 (16 canais virtuais). O teste informa quantidade de WAV, duração por frequência e atraso. Não é uma certificação de todos os protocolos ou de ambos slots simultâneos: o fixture DMR upstream usa uma só voz por portadora. O teste automatizado com ponte simulada valida quatro freqs com ambos slots, inclusive arquivos WAV independentes. O teste offline de 16 canais é útil para testar CPU + DSP + decodificadores reais; os quatro USB físicos, ganho, interferência, classificação e perdas de dados ainda precisam ser avaliados ao vivo.

## Ativação em produção
Abra a interface, Ctrl+F5. Em Receptores, ajuste “Canais (1–4)” individualmente, clique Aplicar. Sugestão inicial: 2 por RTL. Em “Tempos de varredura e modo multicanal” clique “Ativar multicanal (beta)”. Quando estiver estável, aumente 3 e depois 4 por RTL. Não ultrapassa 16 decodificadores simultâneos globalmente, mesmo se houver mais receptores. O modo clássico pode ser reativado pela mesma página após selecionar ganho manual em todos os RTLs, sem reinstalação. O estado é persistido em config.json; alteração provoca reabertura dos RTLs e encerra os canais atuais.

## Arquitetura e limites
- Um único leitor USB por RTL. Durante a permanência em cada janela, FIFO contínua evita descartar blocos entre pedidos. Uma FFT compartilhada por janela de 2.4 MS/s, overlap-save de 5000 amostras, filtro FIR específico NFM/digital estreito ou TETRA e correção de frequência fracionária extraem 96 kS/s IQ por canal. Cada decoder usa TCP IQ local, portas efêmeras vinculadas exclusivamente a 127.0.0.1. FM multicanal requer DSD-neo nativo, independentemente da seleção anterior rtl_fm.
- Enquanto existirem canais ativos, o RTL fica nessa janela. A cada ~1 segundo, vagas podem ser preenchidas com novos candidatos autorizados detectados na mesma janela. Ao concluir todos, retoma varredura; sinais de outras janelas podem ser perdidos durante hold. Não é recepção simultânea de toda faixa.
- A reserva de frequências por janela evita decodificadores duplicados: 10 kHz se houver TETRA e 3 kHz nos demais modos. Não elimina duplicatas históricas nem simulcast entre receptores. A normalização de 1,25 kHz do banco anterior é preservada, sem migrar nomes/gravações.
- Mantém hold configurado por frequência, validação de voz e escopos de frequências autorizadas existentes. Sem chaves ou desbloqueio de comunicações criptografadas.
- Um decodificador DMR por portadora, duas gravações independentes conforme atividade de cada slot. No modo multicanal, limite contínuo de 180s em DMR/P25P2 bloqueia apenas aquele slot (registro persistente removível em Bloqueios), e não o outro slot. Bloqueios antigos de frequência continuam válidos. FM e demais protocolos mantêm bloqueio de frequência. No modo clássico, mantém comportamento legado.
- Não abre novos decodificadores acima de 85% CPU total amostrada ou com memória disponível abaixo de 512 MiB; não mata áudio ativo para reduzir CPU. Limites de fila individual (600ms) e do leitor USB (1s). Se consumidor lento encher fila, encerra apenas seu canal; se aquisição não acompanhar banda larga, encerra janela e reabre leitor. Watchdog segue limitado a erros IQ do dispositivo, não à sobrecarga de CPU.
- A interface mostra quatro posições fixas por RTL, frequência, nome, protocolo, estado, duração de áudio efetivamente acumulado por gravação (separada por slot DMR/P25P2) e hold restante. No modo clássico só a posição 1 é utilizada; demais posições desativadas. Atualização a cada 2 s. Gravações/ouvintes/pesquisa/nomes/metadados/retenção permanecem.

## Ganho adaptativo e AFC

- O AGC inteligente memoriza o ganho por janela nominal em RAM, respeita os degraus do tuner, reduz o ganho quando há saturação e aumenta gradualmente em janelas pouco ocupadas. Em decodificação e hold não altera o ganho; saturação durante a recepção fecha a janela e programa redução para a próxima aquisição.
- O AGC nativo é do tuner; AGC digital RTL2832 desligado. O ganho instantâneo nativo não é mensurável de modo confiável pela biblioteca, por isso o painel exibe "auto (tuner)".
- AFC por canal, limitado por padrão a ±2500 Hz, sem alterar a sintonia RF global, PPM ou a frequência nominal do registro. TETRA usa sua correção própria.
- A classificação FM/digital utiliza evidência de sinal e veto de periodicidade de símbolos. Sinais incertos não são assumidos FM só por falha de uma tentativa digital.

## Monitoramento e retorno ao clássico
```bash
journalctl -u sdr-smartscanner -f
```
Se a CPU ou áudio apresentar problema: desative multicanal pelo painel. Se o painel não responder:
```bash
systemctl stop sdr-smartscanner
python3 - <<'PY'
import json,pathlib
p=pathlib.Path('/opt/sdr-smartscanner/data/config.json')
c=json.loads(p.read_text());c['multichannel_enabled']=False
for r in c['receivers']: r['gain_mode']='manual'
p.write_text(json.dumps(c,indent=2)+'\n')
PY
systemctl start sdr-smartscanner
```
Em uma instalação já existente, restaure o backup do aplicativo correspondente à versão anterior, com serviço parado; não remova dados.

## Validação de desenvolvimento
Testes automatizados de regressão; FIR/FFT, frequência fracionária, rejeição de canais afastados e adjacentes, banda TETRA, stream TCP loopback, FIFO sem descarte entre leituras, quatro bridges simuladas com oito gravações independentes, bloqueio contínuo de um slot preservando o outro. Os testes reais no seu Debian ainda são indispensáveis.
