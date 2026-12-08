import { useAuth } from "../app/providers/AuthProvider";

export const useApi = () => useAuth().api;
export const useCurrentUser = () => useAuth().user;
