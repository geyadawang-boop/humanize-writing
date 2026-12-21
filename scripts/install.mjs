#!/usr/bin/env node
/**
 * humanize-writing 安装器：把技能文件复制到目标 skills 目录，不改环境变量与配置。
 * 已有安装只清理登记过的文件，目标目录里的其他文件一律保留。
 * 用法：npx github:geyadawang-boop/humanize-writing --target <技能目录> [--force]
 */
import {
  cpSync,
  mkdirSync,
  mkdtempSync,
  renameSync,
  lstatSync,
  realpathSync,
  existsSync,
  readFileSync,
  readdirSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import { homedir } from 'node:os';
import { dirname, isAbsolute, join, relative, resolve, basename, posix, win32 } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = realpathSync(resolve(dirname(fileURLToPath(import.meta.url)), '..'));
const MARKER = '.humanize-writing.json';
const NAME = 'humanize-writing';

function usage(code) {
  const text = [
    '用法：npx github:geyadawang-boop/humanize-writing --target <技能目录> [--force]',
    '',
    '示例：',
    '  npx github:geyadawang-boop/humanize-writing --target ~/.claude/skills/humanize-writing',
    '  npx github:geyadawang-boop/humanize-writing --target ./skills/humanize-writing --force',
    '',
    '默认目标：~/.claude/skills/humanize-writing',
    '--force：更新已有安装，只清理上次登记的文件，保留其他文件。',
    '目标非空但缺少安装标识时一律拒绝，避免误删其他技能。',
  ].join('\n');
  (code ? console.error : console.log)(text);
  process.exit(code);
}

function parseArgs(argv) {
  let target = join(homedir(), '.claude', 'skills', 'humanize-writing');
  let force = false;
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--target' || arg === '-t') {
      if (!argv[i + 1]) usage(2);
      target = argv[i + 1];
      i += 1;
    } else if (arg === '--force' || arg === '-f') {
      force = true;
    } else if (arg === '--help' || arg === '-h') {
      usage(0);
    } else {
      console.error('未知参数：' + arg);
      usage(2);
    }
  }
  const expanded = target.replace(/^~(?=$|[\\/])/, homedir());
  return { target: resolve(expanded), force };
}

function fail(code, message) {
  console.error(message);
  process.exit(code);
}

function isInside(parent, child) {
  const rel = relative(parent, child);
  return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel));
}

// Keep direct checkout installs aligned with the published file list.
// Directories in the manifest contain data only. Executables are listed individually.
function packageFiles() {
  const files = ['package.json'];
  for (const entry of PACKAGE.files) {
    const directory = entry.endsWith('/');
    const rel = registeredPath(directory ? entry.slice(0, -1) : entry);
    const full = join(ROOT, rel);
    if (directory) {
      for (const item of readdirSync(full, { withFileTypes: true })) {
        if (item.isFile() && /\.(md|json|jsonl)$/.test(item.name)) {
          files.push(rel + '/' + item.name);
        }
      }
    } else {
      files.push(rel);
    }
  }
  return files;
}

function readMarker(dir) {
  const file = join(dir, MARKER);
  if (!existsSync(file)) return null;
  try {
    const data = JSON.parse(readFileSync(file, 'utf8'));
    if (data.name !== NAME || !Array.isArray(data.files)) return null;
    return data;
  } catch {
    return null;
  }
}

function looksLikeInstall(dir) {
  if (!existsSync(join(dir, 'SKILL.md'))) return false;
  try {
    return JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8')).name === NAME;
  } catch {
    return false;
  }
}

// Resolve existing ancestors too, so symlink/junction aliases cannot bypass source guards.
function canonicalPath(path) {
  if (existsSync(path)) return realpathSync(path);
  return join(canonicalPath(dirname(path)), basename(path));
}

function pathEntryExists(path) {
  try { lstatSync(path); return true; }
  catch (err) { if (err.code === 'ENOENT') return false; throw err; }
}

function registeredPath(rel) {
  if (typeof rel !== 'string' || !rel || posix.isAbsolute(rel) || win32.isAbsolute(rel)) {
    throw new Error('安装清单包含无效路径');
  }
  const parts = rel.split(/[\\/]/);
  if (parts.some((part) => !part || part === '.' || part === '..')) {
    throw new Error('安装清单包含无效路径：' + rel);
  }
  return parts.join('/');
}

function removeRegistered(dir, files) {
  for (const rel of files) {
    const full = join(dir, registeredPath(rel));
    // Never traverse a user-controlled symlink or recursively remove a directory.
    let parent = dirname(full);
    while (parent !== dir) {
      if (existsSync(parent) && lstatSync(parent).isSymbolicLink()) {
        throw new Error('登记路径经过符号链接：' + rel);
      }
      parent = dirname(parent);
    }
    if (existsSync(full) && lstatSync(full).isDirectory()) {
      throw new Error('登记文件已变为目录，拒绝覆盖：' + rel);
    }
    rmSync(full, { force: true });
  }
}

const PACKAGE = JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8'));

const args = parseArgs(process.argv.slice(2));
const target = canonicalPath(args.target);
const { force } = args;
if (isInside(ROOT, target)) {
  fail(2, '目标目录不能是技能源目录或其子目录：' + target);
}
if (isInside(target, ROOT)) {
  fail(2, '目标目录不能是技能源目录的父目录：' + target + '\n为避免误删源码，未做任何改动。');
}

if (existsSync(target) && !statSync(target).isDirectory()) {
  fail(2, '目标路径已存在且不是目录：' + target);
}

// All transaction paths are siblings/on the same filesystem. The exclusive lock
// serializes cooperating installers; an interrupted lock needs manual inspection.
const lock = target + '.humanize-writing.lock';
let transaction = null;
let locked = false;
let movedOld = false;
let committed = false;
try {
  mkdirSync(dirname(target), { recursive: true });
  mkdirSync(lock);
  locked = true;
  const exists = existsSync(target);
  if (exists && !statSync(target).isDirectory()) throw new Error('目标路径已存在且不是目录：' + target);
  const marker = exists ? readMarker(target) : null;
  const empty = !exists || readdirSync(target).length === 0;
  const legacy = exists && !empty && !marker && force && looksLikeInstall(target);
  if (!empty && !marker && !legacy) {
    throw new Error('目标目录非空且不是已识别的 humanize-writing 安装：' + target
      + '\n为避免误删其他技能，未做任何改动。请换空目录，或手动清理后重试。');
  }
  if (marker && !force) throw new Error('目标目录已是 humanize-writing 安装；更新请加 --force。');
  if (existsSync(join(target, MARKER)) && !marker) throw new Error('安装标识损坏，拒绝接管。');
  const files = packageFiles();
  transaction = mkdtempSync(target + '.transaction-');
  const stage = join(transaction, 'stage');
  const backup = join(transaction, 'backup');
  if (exists) cpSync(target, stage, { recursive: true, verbatimSymlinks: true });
  else mkdirSync(stage);
  // Legacy adoption treats only current package paths as owned. Any other paths
  // remain user files; modern manifests additionally remove obsolete owned files.
  removeRegistered(stage, marker ? marker.files : (legacy ? files : []));
  rmSync(join(stage, MARKER), { force: true });
  for (const rel of files) {
    const dest = join(stage, rel);
    let parent = dirname(dest);
    while (parent !== stage) {
      if (existsSync(parent) && (!lstatSync(parent).isDirectory() || lstatSync(parent).isSymbolicLink())) {
        throw new Error('新文件与用户路径冲突：' + rel);
      }
      parent = dirname(parent);
    }
    if (pathEntryExists(dest)) {
      throw new Error('新文件与未登记用户文件冲突：' + rel);
    }
    mkdirSync(dirname(dest), { recursive: true });
    cpSync(join(ROOT, rel), dest, { errorOnExist: true, force: false });
  }
  writeFileSync(join(stage, MARKER),
    JSON.stringify({ name: NAME, version: PACKAGE.version, files }, null, 2) + '\n', { flag: 'wx' });
  if (exists) { renameSync(target, backup); movedOld = true; }
  try {
    renameSync(stage, target);
    committed = true;
  } catch (err) {
    if (movedOld) { renameSync(backup, target); movedOld = false; }
    throw err;
  }
  console.log('已安装到 ' + target);
  console.log('登记文件 ' + files.length + ' 个；其他文件未改动。');
  console.log('查看用法：python -B "' + join(target, 'scripts', 'ai_smell_lint.py') + '" --help');
} catch (err) {
  console.error('安装失败：' + err.message);
  if (movedOld && !committed) console.error('旧安装保留在：' + join(transaction, 'backup') + '；请手动恢复。');
  process.exitCode = 1;
} finally {
  if (transaction && (committed || !movedOld)) {
    try { rmSync(transaction, { recursive: true, force: true }); }
    catch (err) { console.error('暂存目录未清理，请检查：' + transaction + '\n' + err.message); }
  }
  if (locked && (!movedOld || committed)) {
    try { rmSync(lock, { recursive: true }); }
    catch (err) { console.error('安装锁未清理，请检查：' + lock + '\n' + err.message); }
  }
}
