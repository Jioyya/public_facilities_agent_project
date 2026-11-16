# 数据库复原说明（knowledge schema，源自 PostgreSQL 18 + PostGIS）

本目录包含「公共服务设施规则库」完整数据库的纯文本转储 `hx_full_clean.sql`，可在任意装有 **PostgreSQL 15+（推荐 18）且已安装 PostGIS 3.x** 的机器上完整复现。

> 数据来自项目源库 `hx`（schema `knowledge`），导出时间：**2026-11-05**。

---

## 一、前置依赖

| 依赖 | 版本要求 | 说明 |
|---|---|---|
| PostgreSQL | 15 / 16 / 17 / 18 | 推荐与源库一致的 18，向下兼容 15+ |
| PostGIS | 3.x | **必须**，库中含大量 `geometry` 空间字段 |
| pg_trgm | 随 PostgreSQL 自带 | 用于中文模糊检索，需启用 |

> Windows 安装 PostGIS 请从 https://postgis.net/windows_downloads/ 下载与 PostgreSQL 大版本对应的安装包，安装时会自动注册扩展。
> Linux 一般用 `apt install postgresql-18-postgis-3` 或 `yum install postgis30_18` 等。

---

## 二、Windows 一键复原

在**本目录**下打开 PowerShell，执行：

```powershell
# 若系统禁止运行脚本，先执行一次（仅当前进程）：
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# 然后运行（默认会提示输入 postgres 密码）：
.\restore.ps1
```

如 PostgreSQL 不在默认路径，传入 `-PgBin`：

```powershell
.\restore.ps1 -PgBin 'D:\PostgreSQL\18\bin'
```

脚本会自动：① 创建数据库 `hx`（若不存在）；② 创建 `postgis` / `pg_trgm` 扩展；③ 导入全部表结构与数据。

---

## 三、Linux / macOS 复原

在**本目录**下执行（需先 `chmod +x restore.sh`）：

```bash
chmod +x restore.sh
./restore.sh
```

若 psql 不在默认路径，用环境变量指定：

```bash
PG_BIN=/usr/pgsql-18/bin ./restore.sh
```

脚本交互读取超级用户密码，随后自动建库、建扩展、导入数据。

---

## 四、完全手动复原（适用于任何环境）

1. 创建数据库（UTF8 编码）：
   ```sql
   CREATE DATABASE hx WITH TEMPLATE template0 ENCODING 'UTF8';
   ```
2. 连入新库，创建扩展：
   ```sql
   CREATE EXTENSION postgis;
   CREATE EXTENSION pg_trgm;
   ```
3. 导入数据（在pgmin中的 psql tool中执行命令）

\i C:/Users/qiaoy/Desktop/SQLdatabase/hx_full_clean.sql

3. 导入数据：
   ```bash
   psql -h 127.0.0.1 -p 5432 -U postgres -d hx -f C:\Users\qiaoy\Desktop\SQLdatabase\hx_full_clean.sql
   `---

## 五、验证复原成功

```sql
-- 应返回以下大致数量（与源库一致）：
SELECT 'rules_norm'           AS t, count(*) FROM knowledge.rules_norm           UNION ALL
SELECT 'rules_service_req'    AS t, count(*) FROM knowledge.rules_service_requirements UNION ALL
SELECT 'rules_priorities'     AS t, count(*) FROM knowledge.rules_priorities     UNION ALL
SELECT 'rules_constraints'    AS t, count(*) FROM knowledge.rules_constraints    UNION ALL
SELECT 'standards_clauses'    AS t, count(*) FROM knowledge.standards_clauses    UNION ALL
SELECT 'clause_scopes'        AS t, count(*) FROM knowledge.standards_clause_scopes;
```

预期：rules_norm 929、rules_service_requirements 391、rules_priorities 48、rules_constraints 20、standards_clauses 21115、standards_clause_scopes 51714；v_rules_all 视图合计 1413。

---

## 六、关于连接信息

源库连接参数（复原后你本机的库）：

- 主机：`127.0.0.1`（或 `localhost`）
- 端口：`5432`
- 数据库：`hx`
- 用户：`postgres`
- 密码：你本机 postgres 用户的密码
- schema：`knowledge`

若要将本库接入项目代码（抽取/查询工具），把以上信息写入项目根目录 `.env` 的 `POSTGIS_CONN` 字段即可，例如：
`POSTGIS_CONN=postgresql://postgres:你的密码@127.0.0.1:5432/hx`

---

## 七、已知数据局限（复现后同样存在，非复原问题）

1. **社区中心·用地面积**：原 150 / 400 / 4000 ㎡ 三个下限的冲突项已删除，现保留 5 条互不冲突的独立下限（不同标准并存，属合理差异）；
2. **社区中心·服务半径**：原 3 条重复 1000m 已合并为 1 条；
3. **医疗领域 12 条**待核实条款：11 条从未入库、1 条在库已删，现已无残留；
4. **37 条「通用规则」**（原「未归类」，规则名无设施指向）归属待定，按约定保留，不进设施树；
5. **词表缺少「环卫 / 垃圾收集」设施类**，1 条生活垃圾收集规则已删除，但潜在新增规则仍受其影响；
6. 网页中 **37 条「通用规则」**仅在全文检索命中，不进设施树。

以上为有意保留的数据状态，不影响数据库本身的完整复现。
