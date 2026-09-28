#property indicator_chart_window
#property indicator_buffers 12
#property indicator_plots 3

#property indicator_type1 DRAW_COLOR_LINE
#property indicator_type2 DRAW_COLOR_LINE
#property indicator_type3 DRAW_COLOR_LINE

#property indicator_style1 STYLE_SOLID
#property indicator_style2 STYLE_SOLID
#property indicator_style3 STYLE_SOLID

#property indicator_color1 clrDeepSkyBlue,clrTomato
#property indicator_color2 clrYellow
#property indicator_color3 clrDeepSkyBlue,clrTomato

#property copyright "© FARID HELALAT"
#property link "t.me/faridhelalat"
#property version "9.00"

double a0[],a1[],a2[],a3[],a4[],a5[],a6[],a7[],a8[],a9[],a10[],a11[];
uchar q0=0;
datetime t0=0;

double x0(const int i)
  {
   if(a11[i]!=EMPTY_VALUE)
      return(a11[i]);
   if(a10[i]!=EMPTY_VALUE)
      return(a10[i]);
   return(0.0);
  }

int OnInit()
  {
   SetIndexBuffer(0,a0,INDICATOR_DATA);
   SetIndexBuffer(1,a1,INDICATOR_COLOR_INDEX);
   SetIndexBuffer(2,a2,INDICATOR_DATA);
   SetIndexBuffer(3,a3,INDICATOR_COLOR_INDEX);
   SetIndexBuffer(4,a4,INDICATOR_DATA);
   SetIndexBuffer(5,a5,INDICATOR_COLOR_INDEX);
   SetIndexBuffer(6,a6,INDICATOR_CALCULATIONS);
   SetIndexBuffer(7,a7,INDICATOR_CALCULATIONS);
   SetIndexBuffer(8,a8,INDICATOR_CALCULATIONS);
   SetIndexBuffer(9,a9,INDICATOR_CALCULATIONS);
   SetIndexBuffer(10,a10,INDICATOR_CALCULATIONS);
   SetIndexBuffer(11,a11,INDICATOR_CALCULATIONS);

   ArraySetAsSeries(a0,true);
   ArraySetAsSeries(a1,true);
   ArraySetAsSeries(a2,true);
   ArraySetAsSeries(a3,true);
   ArraySetAsSeries(a4,true);
   ArraySetAsSeries(a5,true);
   ArraySetAsSeries(a6,true);
   ArraySetAsSeries(a7,true);
   ArraySetAsSeries(a8,true);
   ArraySetAsSeries(a9,true);
   ArraySetAsSeries(a10,true);
   ArraySetAsSeries(a11,true);

   PlotIndexSetInteger(0,PLOT_SHOW_DATA,false);
   PlotIndexSetInteger(1,PLOT_SHOW_DATA,false);
   PlotIndexSetInteger(2,PLOT_SHOW_DATA,false);
   PlotIndexSetInteger(0,PLOT_LINE_WIDTH,2);
   PlotIndexSetInteger(1,PLOT_LINE_WIDTH,2);
   PlotIndexSetInteger(2,PLOT_LINE_WIDTH,2);
   PlotIndexSetInteger(0,PLOT_DRAW_BEGIN,17);
   PlotIndexSetInteger(1,PLOT_DRAW_BEGIN,17);
   PlotIndexSetInteger(2,PLOT_DRAW_BEGIN,17);

   IndicatorSetString(INDICATOR_SHORTNAME,"Robust");
   IndicatorSetInteger(INDICATOR_DIGITS,_Digits);

   return(INIT_SUCCEEDED);
  }

int OnCalculate(const int rates_total,
                const int prev_calculated,
                const datetime &time[],
                const double &open[],
                const double &high[],
                const double &low[],
                const double &close[],
                const long &tick_volume[],
                const long &volume[],
                const int &spread[])
  {
   if(rates_total<=14)
      return(0);

   ArraySetAsSeries(time,true);
   ArraySetAsSeries(high,true);
   ArraySetAsSeries(low,true);
   ArraySetAsSeries(close,true);

   bool f=(prev_calculated<=0 || prev_calculated>rates_total);
   int l=(f ? rates_total-15 : rates_total-prev_calculated-1);
   if(l<0)
      l=0;
   if(!f && l>rates_total-9)
     {
      f=true;
      l=rates_total-15;
     }

   int m;
   if(f)
     {
      ArrayInitialize(a7,EMPTY_VALUE);
      ArrayInitialize(a8,EMPTY_VALUE);
      a7[rates_total-8]=close[rates_total-8];
      a8[rates_total-8]=close[rates_total-8];
      m=rates_total-9;
      q0=0;
      t0=0;
     }
   else
      m=l;

   for(int i=m;i>=0;i--)
     {
      double v=0.0;
      for(int j=0;j<8;j++)
         v+=MathAbs(close[i+j]-close[i+j+1]);

      double r=(v!=0.0 ? MathAbs(close[i]-close[i+8])/v : 0.0);
      double k=r*0.5333333333333333+0.1333333333333333;
      a7[i]=close[i]*k*k+a7[i+1]*(1.0-k*k);
      k=r*0.2+0.1333333333333333;
      a8[i]=close[i]*k*k+a8[i+1]*(1.0-k*k);
     }

   if(f)
     {
      ArrayInitialize(a10,EMPTY_VALUE);
      ArrayInitialize(a11,EMPTY_VALUE);
     }

   int s=rates_total-15;
   if(s<=l)
     {
      double u=0.0;
      for(int i=rates_total-2;i>=s;i--)
         u+=MathMax(high[i],close[i+1])-MathMin(low[i],close[i+1]);
      a10[s]=u/14.0;
      for(int i=s-1;i>=0;i--)
        {
         double z=MathMax(high[i],close[i+1])-MathMin(low[i],close[i+1]);
         a10[i]=a10[i+1]+(z-(MathMax(high[i+14],close[i+15])-MathMin(low[i+14],close[i+15])))/14.0;
        }
     }
   else
     {
      for(int i=l;i>=0;i--)
        {
         double z=MathMax(high[i],close[i+1])-MathMin(low[i],close[i+1]);
         a10[i]=a10[i+1]+(z-(MathMax(high[i+14],close[i+15])-MathMin(low[i+14],close[i+15])))/14.0;
        }
     }

   if(rates_total>200)
     {
      s=rates_total-201;
      if(s<=l)
        {
         double u=0.0;
         for(int i=rates_total-2;i>=s;i--)
            u+=MathMax(high[i],close[i+1])-MathMin(low[i],close[i+1]);
         a11[s]=u/200.0;
         for(int i=s-1;i>=0;i--)
           {
            double z=MathMax(high[i],close[i+1])-MathMin(low[i],close[i+1]);
            a11[i]=a11[i+1]+(z-(MathMax(high[i+200],close[i+201])-MathMin(low[i+200],close[i+201])))/200.0;
           }
        }
      else
        {
         for(int i=l;i>=0;i--)
           {
            double z=MathMax(high[i],close[i+1])-MathMin(low[i],close[i+1]);
            a11[i]=a11[i+1]+(z-(MathMax(high[i+200],close[i+201])-MathMin(low[i+200],close[i+201])))/200.0;
           }
        }
     }

   for(int i=l;i>=0;i--)
     {
      a6[i]=MathMax(a7[i],a8[i])+x0(i);
      a9[i]=MathMin(a7[i],a8[i])-x0(i);
     }

   for(int i=l;i>=0;i--)
     {
      int j=i+1;

      if(q0==61)
        {
         if(close[j]<a4[j]-x0(j)*0.1)
           {
            a0[i]=a6[i];
            a2[i]=MathMax(a7[i],a8[i]);
            a4[i]=MathMin(a7[i],a8[i]);
            a2[i]=(a2[i]+a4[i])/2.0;
            a1[j]=1.0;
            a5[j]=0.0;
            a1[i]=1.0;
            a5[i]=0.0;
            q0=173;
            t0=time[j];
           }
         else
           {
            a0[i]=MathMax(a7[i],a8[i]);
            a2[i]=MathMin(a7[i],a8[i]);
            a4[i]=(time[i]-t0>PeriodSeconds() ? MathMax(a4[j],a9[i]) : a9[i]);
            a2[i]=(a2[i]+a0[i])/2.0;
            a1[i]=0.0;
            a5[i]=1.0;
           }
        }
      else if(q0==173)
        {
         if(close[j]>a0[j]+x0(j)*0.1)
           {
            a0[i]=MathMax(a7[i],a8[i]);
            a2[i]=MathMin(a7[i],a8[i]);
            a4[i]=a9[i];
            a2[i]=(a2[i]+a0[i])/2.0;
            a1[j]=0.0;
            a5[j]=1.0;
            a1[i]=0.0;
            a5[i]=1.0;
            q0=61;
            t0=time[j];
           }
         else
           {
            a0[i]=(time[i]-t0>PeriodSeconds() ? MathMin(a0[j],a6[i]) : a6[i]);
            a2[i]=MathMax(a7[i],a8[i]);
            a4[i]=MathMin(a7[i],a8[i]);
            a2[i]=(a2[i]+a4[i])/2.0;
            a1[i]=1.0;
            a5[i]=0.0;
           }
        }
      else
        {
         if(close[j]>a6[j]+x0(j)*0.1)
           {
            a0[i]=MathMax(a7[i],a8[i]);
            a2[i]=MathMin(a7[i],a8[i]);
            a4[i]=a9[i];
            a2[i]=(a2[i]+a0[i])/2.0;
            a1[i]=0.0;
            a5[i]=1.0;
            q0=61;
            t0=time[j];
           }
         else if(close[j]<a9[j]-x0(j)*0.1)
           {
            a0[i]=a6[i];
            a2[i]=MathMax(a7[i],a8[i]);
            a4[i]=MathMin(a7[i],a8[i]);
            a2[i]=(a2[i]+a4[i])/2.0;
            a1[i]=1.0;
            a5[i]=0.0;
            q0=173;
            t0=time[j];
           }
        }

      a3[i]=0.0;
     }

   return(rates_total);
  }
