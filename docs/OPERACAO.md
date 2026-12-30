# Operação e manutenção — v1.0.0

Configure ou altere faixas, protocolos e gravação na mesma tela **Receptores → Adicionar receptor USB / Editar faixas e gravação**. Para suspender a gravação de uma faixa, escolha **Somente varredura** e salve. Comandos legados de autorização não desativam a política de gravação por faixa. Veja [instalação e configuração](INSTALACAO.md).

O painel admin apresenta cada RTL, quatro posições de canais, piso de ruído, clipping, ganho, PPM, SNR, espectro, progresso da varredura e candidatos. O modo clássico usa uma posição; o multicanal precisa de ativação explícita e pode começar com dois canais por dispositivo. Um RTL não escuta outras janelas enquanto segura canais ativos.

Na aba Gravações, pesquise em MHz, com ponto ou vírgula; clique na frequência para filtrar. A listagem possui até 50 itens por página e a atualização manual é padrão, evitando mudanças durante a reprodução. O admin poderá atribuir nomes para frequência e para frequência+protocolo+TG. A retenção é de 100 WAVs concluídos por agrupamento de 1,25 kHz (somando protocolos, slots e TGs). Novas gravações abaixo de 2 segundos são descartadas. A exclusão remove arquivo e registro; não é backup.

## Ganho RF e AFC

Em Receptores, selecione o modo por dispositivo:
- Manual: fixa o ganho ao degrau de hardware mais próximo.
- AGC nativo: permite controle automático pelo tuner, sem valor instantâneo confiável em dB.
- AGC inteligente: ajuste por janela; ganho inicial configurado, limites padrão 15–45 dB e memória em RAM até reabertura do RTL. O ganho fica fixo durante a decodificação. Redução por clipping pode encerrar a janela para nova aquisição.

Ambos os modos automáticos exigem multicanal. Antes de retornar ao clássico, escolha Manual em todos os RTLs. Para comparar os modos, mantenha o mesmo receptor, antena, PPM e SNR e alterne períodos de observação equivalentes. Compare clipping, SNR dos mesmos sinais, gravações válidas e qualidade, não apenas o piso de ruído. A retenção limita contagens em canais muito movimentados.

AFC por canal é independente do ganho RF e do PPM. O limite padrão é 2500 Hz e a correção não altera a frequência nominal das gravações. O ganho de áudio digital por protocolo é independente do ganho de RF.

## Contas
Somente via SSH no servidor instalado:

```bash
python3 /opt/sdr-smartscanner/app/manage_listener.py add ouvinte
python3 /opt/sdr-smartscanner/app/manage_listener.py passwd ouvinte
python3 /opt/sdr-smartscanner/app/manage_listener.py list
python3 /opt/sdr-smartscanner/app/manage_listener.py remove ouvinte
```

O script solicita senha; não a coloque na linha de comando. Admin tem controle total do scanner; ouvinte só vê e reproduz as gravações. HTTP Basic não cifra credenciais; use HTTPS, VPN ou túnel SSH. Não publique um endpoint de gravações aberto.

## Diagnóstico
```bash
systemctl status sdr-smartscanner --no-pager
journalctl -u sdr-smartscanner -f
df -h /
free -h
lsusb -t
```
Não execute rtl_test enquanto o SmartScanner usa os mesmos dongles. O watchdog recupera o RTL identificado; não substitui a investigação de alimentação/cabos e saturação.

## Backup e restauração
Os scripts backup.sh, restore.sh e recovery.py são para instalação existente em /opt/sdr-smartscanner. Execute em janela de manutenção. O backup frio interrompe temporariamente o serviço, inclui dados, gravações e credenciais, e precisa ficar em armazenamento privado e protegido.

```bash
sudo bash /opt/sdr-smartscanner/backup.sh /root/smartscanner-backup.tar.gz
# Somente na máquina de destino já instalada, depois de conferir:
sudo bash /opt/sdr-smartscanner/restore.sh /root/smartscanner-backup.tar.gz --confirm-replace
```

O restore valida arquivo, configuração e banco, e preserva o diretório de dados anterior. Nunca envie o backup para o GitHub.
