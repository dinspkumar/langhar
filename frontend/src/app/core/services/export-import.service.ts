import { HttpClient, HttpResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export interface ImportResult {
  format_version: number;
  imported: Record<string, number>;
}

@Injectable({ providedIn: 'root' })
export class ExportImportService {
  private readonly http = inject(HttpClient);

  /** Downloads the export file; the full response carries the server filename. */
  download(fromDate?: string, toDate?: string): Observable<HttpResponse<Blob>> {
    const params: Record<string, string> = {};
    if (fromDate) params['from_date'] = fromDate;
    if (toDate) params['to_date'] = toDate;
    return this.http.get('/api/export/download', {
      params,
      observe: 'response',
      responseType: 'blob',
    });
  }

  importFile(file: File): Observable<ImportResult> {
    const formData = new FormData();
    formData.append('file', file);
    return this.http.post<ImportResult>('/api/export/import', formData);
  }
}
