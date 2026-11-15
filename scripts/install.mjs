#!/usr/bin/env node
/**
 * humanize-writing 安装器：把技能文件复制到目标 skills 目录，不改环境变量与配置。
 * 已有安装只清理登记过的文件，目标目录里的其他文件一律保留。
 * 用法：npx github:geyadawang-boop/humanize-writing --target <技能目录> [--force]
 */
import {
  cpSync,
  existsSync,
  readFileSync,
  readdirSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import { homedir } from 'node:os';
import { dirname, isAbsolute, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const SKIP = new Set(['.git', 'node_modules', '__pycache__', '.trae-cn', '.claude']);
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

function listFiles(dir) {
  const files = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (SKIP.has(entry.name) || entry.name === MARKER) continue;
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      files.push(...listFiles(full));
    } else if (entry.isFile() && !entry.name.endsWith('.pyc')) {
      files.push(full);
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

function removeRegistered(dir, files) {
  for (const rel of files) {
    if (typeof rel !== 'string' || !rel) continue;
    const full = resolve(dir, rel);
    if (!isInside(dir, full)) continue;
    try {
      rmSync(full, { force: true });
    } catch (err) {
      fail(1, '无法清理已登记文件：' + full + '\n' + err.message);
    }
  }
}

function packageVersion() {
  try {
    return JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8')).version || 'unknown';
  } catch {
    return 'unknown';
  }
}

const { target, force } = parseArgs(process.argv.slice(2));

if (isInside(ROOT, target)) {
  fail(2, '目标目录不能是技能源目录或其子目录：' + target);
}
if (isInside(target, ROOT)) {
  fail(2, '目标目录不能是技能源目录的父目录：' + target + '\n为避免误删源码，未做任何改动。');
}

const exists = existsSync(target);
if (exists && !statSync(target).isDirectory()) {
  fail(2, '目标路径已存在且不是目录：' + target);
}
const marker = exists ? readMarker(target) : null;
const empty = !exists || readdirSync(target).length === 0;

if (exists && !empty) {
  if (!marker) {
    if (!force || !looksLikeInstall(target)) {
      fail(1, '目标目录非空且不是已识别的 humanize-writing 安装：' + target
        + '\n为避免误删其他技能，未做任何改动。请换空目录，或手动清理后重试。');
    }
  } else if (!force) {
    fail(1, '目标目录已是 humanize-writing 安装：' + target
      + '\n更新请加 --force（只清理登记文件，保留其他文件）。');
  }
  if (marker) removeRegistered(target, marker.files);
}

const files = listFiles(ROOT).map((file) => relative(ROOT, file));

cpSync(ROOT, target, {
  recursive: true,
  filter: (src) => {
    const rel = relative(ROOT, src);
    if (!rel) return true;
    if (rel.split(/[\\/]/).some((part) => SKIP.has(part))) return false;
    return !rel.endsWith('.pyc');
  },
});

writeFileSync(
  join(target, MARKER),
  JSON.stringify({ name: NAME, version: packageVersion(), files }, null, 2) + '\n',
);

console.log('已安装到 ' + target);
console.log('登记文件 ' + files.length + ' 个；其他文件未改动。');
console.log('验证：python -B "' + join(target, 'tests', 'selftest.py') + '"');
