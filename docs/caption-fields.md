# 取机台协议

| 命令 | 常用字段 |
|---|---|
| request-receiver | code、session、group、asked、needed、priority、language、mode |
| create-offer | offer、request、limit |
| sign-reservation | request、offer、signature、devices |
| record-visit | reservation、kind、reference、at、locker、confirmed_device |
| cancel-reservation | request、reference、reason、at |
| record-receipt | receipt、reservation、version、usable |
| withdraw-receipt | receipt |
| receipt-ledger | event |

mode 可为 display 或 loop。kind 可为 collect 或 return。设备状态包括 ready、charging、maintenance、retired。版本与标签定义见 domain/schema.sql、domain/equipment_desk.py、domain/group_book.py、domain/loan_desk.py 和 domain/loan_receipts.py。
