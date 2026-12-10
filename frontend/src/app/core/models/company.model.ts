export interface CompanyProfile {
  company_name: string;
  tagline?: string | null;
  address: string;
  state?: string | null;
  gstin: string;
  pan?: string | null;
  phone?: string | null;
  email?: string | null;
  updated_at?: string | null;
}

export interface CompanyProfileUpdate {
  company_name: string;
  tagline: string;
  address: string;
  state: string;
  gstin: string;
  pan: string;
  phone: string;
  email: string;
}
