type UploadFile = Pick<File, 'name' | 'type'>;
export const PAGE_TYPES = ['application/pdf', 'image/png', 'image/jpeg', 'image/gif', 'image/webp'];
export const ACCEPTED_TYPES = [...PAGE_TYPES, 'text/html', '.html', '.htm'];
const extensions = ['.pdf', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.html', '.htm'];

export function isSupportedFile(file: UploadFile) {
  return ACCEPTED_TYPES.includes(file.type) ||
    (!file.type && extensions.some(ext => file.name.toLowerCase().endsWith(ext)));
}

export function isPdfFile(file: UploadFile) {
  return file.type === 'application/pdf' || (!file.type && /\.pdf$/i.test(file.name));
}

export function isHtmlFile(file: UploadFile) {
  return file.type === 'text/html' || (!file.type && /\.html?$/i.test(file.name));
}

export function isPhoto(file: UploadFile) {
  return isSupportedFile(file) && !isPdfFile(file) && !isHtmlFile(file);
}

export function dropProblem(files: UploadFile[]): string | null {
  if (!files.length) return 'Choose a PDF, HTML file or image.';
  const bad = files.find(file => !isSupportedFile(file));
  if (bad) return `“${bad.name}” is unsupported. Choose PDF, HTML, PNG, JPEG, GIF or WebP.`;
  if (files.length > 1 && files.some(isHtmlFile)) return 'Upload one HTML report at a time, separately from PDFs and images.';
  return null;
}

export function chooseIntakeRoute(files: UploadFile[]) {
  const message = dropProblem(files);
  if (message) return { kind: 'problem', message } as const;
  if (files.length === 1) return { kind: 'single' } as const;
  return { kind: files.some(isPhoto) ? 'group' : 'batch' } as const;
}
