import { useQuery } from '@tanstack/vue-query';
import * as progressApi from '../../api/progress';
import * as calendarApi from '../../api/calendar';
import * as subscriptionsApi from '../../api/subscriptions';
import { addDays, getStartOfToday } from '../calendar/calendarUtils';
import type {
  CalendarData,
  DashboardProgressResponseData,
  SubscriptionData,
} from '../../types';

export function useDashboardProgress() {
  return useQuery<DashboardProgressResponseData>({
    queryKey: ['progress', 'dashboard'],
    queryFn: () => progressApi.getDashboard(),
    staleTime: 60 * 1000,
  });
}

export function useDashboardCalendar() {
  return useQuery<CalendarData>({
    queryKey: ['calendar', 'dashboard'],
    queryFn: () => {
      const fromDate = getStartOfToday();
      const toDate = addDays(fromDate, 30);
      toDate.setHours(23, 59, 59, 999);
      return calendarApi.getCalendar({
        from_date: fromDate.toISOString(),
        to_date: toDate.toISOString(),
      });
    },
    staleTime: 60 * 1000,
  });
}

export function useDashboardSubscription() {
  return useQuery<SubscriptionData>({
    queryKey: ['subscriptions', 'current'],
    queryFn: () => subscriptionsApi.getCurrentSubscription(),
    staleTime: 5 * 60 * 1000,
  });
}
